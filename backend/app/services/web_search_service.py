
import asyncio
from typing import Any
from urllib.parse import (
    parse_qsl,
    urlencode,
    urlsplit,
    urlunsplit,
)

from tavily import TavilyClient

from app.core.config import settings
from app.core.logging import get_logger


logger = get_logger(__name__)


class WebSearchError(RuntimeError):
    """Raised when the web search backend fails to execute queries."""


class WebSearchService:

    FRAMEWORKS = {
        "LangGraph": {
            "focus": (
                "StateGraph nodes edges shared state persistence "
                "subgraphs orchestration runtime"
            ),
            "domains": [
                "docs.langchain.com",
                "github.com/langchain-ai",
            ],
            "topic_queries": {
                "architecture": (
                    "LangGraph architecture graph execution model "
                    "StateGraph nodes edges state reducers runtime "
                    "official documentation"
                ),
                "features": (
                    "LangGraph features persistence checkpointing "
                    "memory streaming human in the loop subgraphs "
                    "official documentation"
                ),
                "use_cases": (
                    "LangGraph practical applications use cases "
                    "examples workflows agents when to use LangGraph "
                    "official documentation"
                ),
            },
        },
        "CrewAI": {
            "focus": (
                "agents crews tasks flows memory processes "
                "orchestration architecture"
            ),
            "domains": [
                "docs.crewai.com",
                "github.com/crewaiinc",
            ],
            "topic_queries": {
                "architecture": (
                    "CrewAI architecture agents crews tasks processes "
                    "sequential hierarchical flows orchestration "
                    "official documentation"
                ),
                "features": (
                    "CrewAI features tools memory knowledge guardrails "
                    "planning delegation structured outputs "
                    "official documentation"
                ),
                "use_cases": (
                    "CrewAI practical applications use cases examples "
                    "business automation workflows industry applications "
                    "when to use crews and flows official documentation"
                ),
            },
        },
        "AutoGen": {
            "focus": (
                "Microsoft AutoGen stable documentation "
                "AgentChat Core API agents messaging runtime "
                "multi-agent conversation architecture orchestration"
            ),
            "domains": [
                "microsoft.github.io",
                "github.com/microsoft",
            ],
            "topic_queries": {
                "architecture": (
                    "Microsoft AutoGen stable architecture "
                    "AgentChat Core agents teams messages runtime "
                    "event driven architecture official documentation "
                    "site:microsoft.github.io/autogen/stable"
                ),
                "features": (
                    "Microsoft AutoGen stable features agents tools "
                    "team communication group chat orchestration "
                    "termination conditions official documentation "
                    "site:microsoft.github.io/autogen/stable"
                ),
                "use_cases": (
                    "Microsoft AutoGen practical applications examples "
                    "multi agent workflows coding research task automation "
                    "when to use AutoGen official documentation "
                    "site:microsoft.github.io/autogen/stable"
                ),
            },
        },
    }

    def __init__(self):

        if not settings.tavily_api_key:
            raise ValueError(
                "Tavily API key is not configured."
            )

        self.client = TavilyClient(
            api_key=settings.tavily_api_key
        )
        self.last_search_status: dict[str, Any] = {}

    @staticmethod
    def _normalize_url(url: str) -> str | None:
        """Normalize URLs to prevent duplicate documentation sources."""

        if not isinstance(url, str) or not url.strip():
            return None

        try:
            parsed = urlsplit(url.strip())

            if (
                parsed.scheme.lower() not in ("http", "https")
                or not parsed.hostname
            ):
                return None

            hostname = parsed.hostname.lower()
            port = parsed.port

            if port and port not in (80, 443):
                hostname = f"{hostname}:{port}"

            path = parsed.path.rstrip("/") or "/"

            tracking_parameters = {
                "fbclid",
                "gclid",
                "ref",
                "source",
            }

            query_parameters = [
                (key, value)
                for key, value in parse_qsl(
                    parsed.query,
                    keep_blank_values=True
                )
                if (
                    not key.lower().startswith("utm_")
                    and key.lower() not in tracking_parameters
                )
            ]

            normalized_query = urlencode(query_parameters)

            return urlunsplit((
                "https",
                hostname,
                path,
                normalized_query,
                "",
            ))

        except ValueError:
            return None

    async def _search_one(
        self,
        query: str,
        max_results: int,
        domains: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Execute one Tavily search and preserve full available content."""

        search_arguments = {
            "query": query,
            "search_depth": "advanced",
            "max_results": max_results,
            "include_answer": False,
            "include_raw_content": "markdown",
        }

        if domains:
            search_arguments["include_domains"] = domains

        try:

            response = await asyncio.to_thread(
                self.client.search,
                **search_arguments
            )

            if not isinstance(response, dict):
                logger.warning(
                    "Unexpected Tavily response type",
                    extra={
                        "event": "tavily_unexpected_response",
                        "query": query,
                        "response_type": type(response).__name__,
                    },
                )
                raise WebSearchError(
                    f"Unexpected Tavily response for query: {query}"
                )

            results = []

            for item in response.get("results", []):

                if not isinstance(item, dict):
                    continue

                snippet = item.get("content", "")
                raw_content = item.get("raw_content", "")

                if not isinstance(snippet, str):
                    snippet = ""

                if not isinstance(raw_content, str):
                    raw_content = ""

                content = (
                    raw_content.strip()
                    or snippet.strip()
                )

                results.append({
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "content": content,
                    "raw_content": raw_content,
                    "snippet": snippet,
                    "score": item.get("score", 0.0),
                    "search_query": query,
                    "is_official_search": bool(domains),
                })

            return results

        except WebSearchError:
            raise
        except Exception as exc:

            logger.error(
                "Tavily search failed",
                extra={
                    "event": "tavily_search_failed",
                    "query": query,
                    "error": str(exc),
                },
            )

            raise WebSearchError(
                f"Tavily search failed for query '{query}': {exc}"
            ) from exc

    async def search(
        self,
        query: str,
        max_results: int = 5,
        frameworks: list[str] | None = None,
        topics: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Search official framework documentation by framework and requested topics."""

        if not isinstance(query, str) or not query.strip():
            raise ValueError(
                "Search query cannot be empty."
            )

        user_query = query.strip()

        framework_result_limit = max(
            3,
            min(max_results, 10)
        )

        selected_frameworks = [
            framework
            for framework in (frameworks or list(self.FRAMEWORKS.keys()))
            if framework in self.FRAMEWORKS
        ] or list(self.FRAMEWORKS.keys())

        requested_topics = [
            str(topic).strip()
            for topic in (topics or [])
            if isinstance(topic, str) and topic.strip()
        ]

        search_tasks = []

        for framework in selected_frameworks:
            config = self.FRAMEWORKS[framework]

            logger.info(
                "Searching official documentation",
                extra={
                    "event": "framework_search_started",
                    "framework": framework,
                },
            )

            # Search using the original user question.
            framework_query = (
                f"{framework} {user_query} "
                f"official documentation "
                f"{config['focus']}"
            )

            search_tasks.append(
                self._search_one(
                    query=framework_query,
                    max_results=framework_result_limit,
                    domains=config["domains"],
                )
            )

            # Search architecture, features, and practical use cases
            # independently to improve evidence coverage.
            for topic, topic_query in config[
                "topic_queries"
            ].items():

                targeted_query = (
                    f"{framework} {topic_query} "
                    f"Relevant research question: {user_query}"
                )

                logger.debug(
                    "Adding targeted topic search",
                    extra={
                        "event": "targeted_search_added",
                        "framework": framework,
                        "topic": topic,
                    },
                )

                search_tasks.append(
                    self._search_one(
                        query=targeted_query,
                        max_results=framework_result_limit,
                        domains=config["domains"],
                    )
                )

            # Add focused queries for specific requested sub-topics
            # (e.g., StateGraph, Persistence, Human-in-the-loop).
            if requested_topics:
                for start in range(0, min(len(requested_topics), 8), 4):
                    topic_slice = " ".join(requested_topics[start:start + 4])
                    specific_query = (
                        f"{framework} {topic_slice} "
                        f"official documentation"
                    )
                    search_tasks.append(
                        self._search_one(
                            query=specific_query,
                            max_results=framework_result_limit,
                            domains=config["domains"],
                        )
                    )

        # Keep a general discovery search for additional sources.
        search_tasks.append(
            self._search_one(
                query=user_query,
                max_results=max(max_results, framework_result_limit),
            )
        )

        search_responses = await asyncio.gather(
            *search_tasks,
            return_exceptions=True,
        )

        combined_results = []
        seen_urls = set()
        failed_tasks = 0
        errors: list[str] = []

        for search_response in search_responses:

            if isinstance(search_response, Exception):
                failed_tasks += 1
                errors.append(str(search_response))
                logger.warning(
                    "Search task failed",
                    extra={
                        "event": "search_task_failed",
                        "error": str(search_response),
                    },
                )
                continue

            if not isinstance(search_response, list):
                continue

            for result in search_response:

                url = result.get("url", "")

                normalized_url = self._normalize_url(url)

                if not normalized_url:
                    continue

                if normalized_url in seen_urls:
                    continue

                seen_urls.add(normalized_url)
                combined_results.append(result)

        self.last_search_status = {
            "total_tasks": len(search_tasks),
            "failed_tasks": failed_tasks,
            "results_count": len(combined_results),
            "errors": errors,
        }

        if search_tasks and failed_tasks == len(search_tasks) and not combined_results:
            logger.error(
                "All web search tasks failed",
                extra={
                    "event": "all_search_tasks_failed",
                    "failed_tasks": failed_tasks,
                    "total_tasks": len(search_tasks),
                },
            )
            raise WebSearchError(
                errors[0] if errors else "All web search queries failed."
            )

        full_content_count = sum(
            1
            for result in combined_results
            if result.get("raw_content")
        )
        logger.info(
            "Web search completed",
            extra={
                "event": "web_search_completed",
                "total_results": len(combined_results),
                "full_content_results": full_content_count,
                "failed_tasks": failed_tasks,
            },
        )

        return combined_results
