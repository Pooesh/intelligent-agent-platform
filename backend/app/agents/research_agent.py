
import asyncio
from dataclasses import dataclass, field
from enum import Enum
import inspect
import re
from urllib.parse import urlsplit, urlunsplit

from app.core.logging import get_logger
from app.services.web_search_service import WebSearchService
from app.agents.research.evidence_extractor import EvidenceExtractor


logger = get_logger(__name__)


class ResearchStatus(str, Enum):
    """Classification of a research pipeline execution outcome."""

    SUCCESS = "success"
    SEARCH_FAILURE = "search_failure"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    EXTRACTION_FAILURE = "extraction_failure"


@dataclass
class ResearchOutcome:
    """Structured outcome returned by ResearchAgent.research."""

    status: ResearchStatus
    report: str
    user_query: str = ""
    target_frameworks: list[str] = field(default_factory=list)
    frameworks_with_evidence: list[str] = field(default_factory=list)
    missing_frameworks: list[str] = field(default_factory=list)
    sources_count: int = 0
    evidence_count: int = 0
    error: str | None = None


class ResearchAgent:

    FRAMEWORKS = [
        "LangGraph",
        "CrewAI",
        "AutoGen",
    ]

    # Used to identify which topics the user explicitly requested.
    TOPIC_KEYWORDS = {
        "Architecture": (
            "architecture",
            "architectural",
            "graph-based",
            "graph structure",
            "components",
            "building blocks",
        ),
        "StateGraph": (
            "stategraph",
            "state graph",
        ),
        "Nodes": (
            "node",
            "nodes",
        ),
        "Edges": (
            "edge",
            "edges",
            "conditional edge",
        ),
        "Shared state": (
            "shared state",
            "graph state",
            "state schema",
            "state management",
            "state object",
        ),
        "Persistence": (
            "persistence",
            "checkpoint",
            "checkpointer",
            "durable execution",
            "save and resume",
        ),
        "Memory": (
            "memory",
            "long-term memory",
            "short-term memory",
        ),
        "Tool integration": (
            "tool",
            "tools",
            "tool calling",
            "tool integration",
        ),
        "Multi-agent collaboration": (
            "multi-agent",
            "multi agent",
            "agent collaboration",
            "agent communication",
        ),
        "Streaming": (
            "streaming",
            "stream",
            "event stream",
        ),
        "Human-in-the-loop": (
            "human-in-the-loop",
            "human in the loop",
            "human intervention",
            "human review",
            "human approval",
        ),
        "Workflow execution": (
            "workflow",
            "workflows",
            "execution flow",
            "orchestration",
        ),
        "Use cases": (
            "use case",
            "use cases",
            "applications",
            "application",
            "when to use",
        ),
    }

    # Stricter signals used to determine whether evidence actually
    # establishes a requested topic.
    #
    # These are intentionally more specific than TOPIC_KEYWORDS.
    # For example, "interrupt" by itself does not establish
    # Human-in-the-loop functionality.
    TOPIC_EVIDENCE_KEYWORDS = {
        "Architecture": (
            "architecture",
            "architectural",
            "graph-based",
            "graph structure",
            "building blocks",
            "system design",
            "framework design",
            "runtime architecture",
        ),
        "StateGraph": (
            "stategraph",
            "state graph",
        ),
        "Nodes": (
            "node",
            "nodes",
        ),
        "Edges": (
            "edge",
            "edges",
            "conditional edge",
        ),
        "Shared state": (
            "shared state",
            "graph state",
            "state schema",
            "state management",
            "state object",
        ),
        "Persistence": (
            "persistence",
            "checkpoint",
            "checkpointer",
            "durable execution",
            "save and resume",
            "resume execution",
            "persist state",
            "persisted state",
            "thread state",
        ),
        "Memory": (
            "memory",
            "long-term memory",
            "short-term memory",
        ),
        "Tool integration": (
            "tool integration",
            "tool calling",
            "tool calls",
            "tool execution",
            "uses tools",
            "use tools",
        ),
        "Multi-agent collaboration": (
            "multi-agent",
            "multi agent",
            "agent collaboration",
            "agent communication",
            "agents communicate",
            "multiple agents",
        ),
        "Streaming": (
            "streaming",
            "stream",
            "event stream",
            "stream tokens",
            "stream events",
        ),
        "Human-in-the-loop": (
            "human-in-the-loop",
            "human in the loop",
            "human intervention",
            "human review",
            "human approval",
            "human feedback",
            "manual approval",
            "pause for human",
            "resume after human",
            "interrupt for human",
            "interrupt before human",
        ),
        "Workflow execution": (
            "workflow execution",
            "workflow orchestration",
            "execution flow",
            "orchestration",
            "workflow runtime",
            "execute workflows",
        ),
        "Use cases": (
            "use case",
            "use cases",
            "when to use",
            "designed for",
            "suitable for",
            "ideal for",
            "conversational applications",
            "real-world applications",
            "applications such as",
            "single-agent applications",
            "multi-agent applications",
            "agentic applications",
            "customer support",
            "customer service",
            "research assistant",
            "automated research",
            "financial analysis",
            "report generation",
            "question answering",
            "recommendation system",
            "recommendation systems",
            "market research",
            "document summarization",
            "conversational assistant",
            "conversational assistants",
            "exploratory data analysis",
            "multi-stage document processing",
            "structured content generation",
        ),
    }

    SOURCE_QUALITY = {
        "LangGraph": {
            "python_docs": 100,
            "javascript_docs": 65,
            "github_readme": 45,
        },
        "CrewAI": {
            "official_docs": 100,
            "github_readme": 45,
        },
        "AutoGen": {
            "current_docs": 100,
            "github_readme": 45,
        },
    }

    def __init__(self):
        self.web_search_service = WebSearchService()
        self.evidence_extractor = EvidenceExtractor()
        self.last_outcome: ResearchOutcome | None = None

    @staticmethod
    def _normalize_url(url: str) -> str | None:
        """Normalize HTTPS URLs for consistent source matching."""

        if not isinstance(url, str) or not url.strip():
            return None

        try:
            parsed = urlsplit(url.strip())

            if (
                parsed.scheme.lower() != "https"
                or not parsed.hostname
            ):
                return None

            hostname = parsed.hostname.lower()
            path = re.sub(r"/{2,}", "/", parsed.path)
            path = path.rstrip("/") or "/"

            return urlunsplit((
                "https",
                hostname,
                path,
                "",
                "",
            ))

        except ValueError:
            return None

    @classmethod
    def _detect_target_frameworks(
        cls,
        user_query: str,
    ) -> list[str]:
        """Detect explicitly requested frameworks."""

        query = user_query.lower()

        patterns = {
            "LangGraph": r"\blang[\s-]?graph\b",
            "CrewAI": r"\bcrew[\s-]?ai\b",
            "AutoGen": r"\bauto[\s-]?gen\b",
        }

        detected = []

        for framework in cls.FRAMEWORKS:
            if re.search(patterns[framework], query):
                detected.append(framework)

        return detected or cls.FRAMEWORKS.copy()

    def _get_source_framework(self, url: str) -> str | None:
        """Delegate official source validation to EvidenceExtractor."""

        return self.evidence_extractor.resolve_official_framework(url)

    @staticmethod
    def _prepare_source_content(content: str) -> str:
        """Remove page chrome and normalize documentation content."""

        if not isinstance(content, str) or not content.strip():
            return ""

        content = (
            content
            .replace("\\r\\n", "\n")
            .replace("\\n", "\n")
            .replace("\\r", "\n")
            .replace("\\t", " ")
        )

        content = re.sub(
            r"!\[[^\]]*\]\([^)]*\)",
            " ",
            content,
        )

        content = re.sub(
            r"\[([^\]]+)\]\((?:https?://|/)[^)]*\)",
            r"\1",
            content,
        )

        content = re.sub(
            r"<img\b[^>]*>",
            " ",
            content,
            flags=re.IGNORECASE,
        )

        cleaned_lines = []

        noise_markers = (
            "copilot ai coding agent",
            "github.com/features/copilot",
            "github copilot",
            "sign in to github",
            "sign up for github",
        )

        for line in content.splitlines():
            lowered = line.lower()

            if any(marker in lowered for marker in noise_markers):
                continue

            cleaned_lines.append(line)

        return "\n".join(cleaned_lines)

    @staticmethod
    def _is_archived_autogen_source(result: dict) -> bool:
        """Delegate archived AutoGen detection to EvidenceExtractor."""

        return EvidenceExtractor._is_archived_autogen(result)

    @staticmethod
    def _is_source_relevant_to_framework(
        result: dict,
        framework: str,
    ) -> bool:
        """Reject pages clearly belonging to another framework."""

        title = str(result.get("title", "")).lower()
        url = str(result.get("url", "")).lower()
        page_identity = f"{title} {url}"

        other_frameworks = {
            "LangGraph": ("crewai", "autogen"),
            "CrewAI": ("langgraph", "autogen"),
            "AutoGen": ("langgraph", "crewai"),
        }

        cross_framework_terms = (
            "migration",
            "migrating",
            "migrate",
            "integration",
            "integrating",
            "comparison",
            "compare",
            "versus",
            " vs ",
        )

        mentions_other_framework = any(
            name in page_identity
            for name in other_frameworks.get(framework, ())
        )

        mentions_cross_framework_context = any(
            term in page_identity
            for term in cross_framework_terms
        )

        if mentions_other_framework and mentions_cross_framework_context:
            return False

        return True

    @staticmethod
    def _query_terms(user_query: str) -> set[str]:
        """Extract useful query terms for source relevance scoring."""

        ignored_terms = {
            "compare", "comparison", "explain", "describe",
            "discuss", "analyze", "analysis", "architecture",
            "architectures", "feature", "features", "framework",
            "frameworks", "use", "uses", "using", "used",
            "cases", "case", "including", "between", "and",
            "the", "for", "with", "from", "into", "about",
            "what", "how", "why", "which", "their", "its", "all",
        }

        terms = re.findall(
            r"[a-zA-Z][a-zA-Z0-9_-]{2,}",
            user_query.lower(),
        )

        return {
            term
            for term in terms
            if term not in ignored_terms
        }

    def _source_priority(
        self,
        result: dict,
        framework: str,
        user_query: str,
    ) -> int:
        """Score source quality and relevance."""

        url = str(result.get("url", "")).lower()
        title = str(result.get("title", "")).lower()

        score = 0

        if framework == "LangGraph":

            if "docs.langchain.com/oss/python/langgraph" in url:
                score += self.SOURCE_QUALITY["LangGraph"]["python_docs"]

            elif "docs.langchain.com/oss/javascript/langgraph" in url:
                score += self.SOURCE_QUALITY["LangGraph"]["javascript_docs"]

            elif "github.com/langchain-ai/langgraph" in url:
                score += self.SOURCE_QUALITY["LangGraph"]["github_readme"]

        elif framework == "CrewAI":

            if "docs.crewai.com" in url:
                score += self.SOURCE_QUALITY["CrewAI"]["official_docs"]

            elif "github.com/crewaiinc/crewai" in url:
                score += self.SOURCE_QUALITY["CrewAI"]["github_readme"]

        elif framework == "AutoGen":

            if "microsoft.github.io/autogen" in url:
                score += self.SOURCE_QUALITY["AutoGen"]["current_docs"]

            elif "github.com/microsoft/autogen" in url:
                score += self.SOURCE_QUALITY["AutoGen"]["github_readme"]

        query_terms = self._query_terms(user_query)

        searchable_text = (
            title
            + " "
            + url
            + " "
            + str(result.get("content", ""))[:5000].lower()
        )

        for term in query_terms:
            if re.search(
                r"(?<![a-z0-9])"
                + re.escape(term)
                + r"(?![a-z0-9])",
                searchable_text,
            ):
                score += 3

        if any(
            term in title
            for term in (
                "graph api", "stategraph", "persistence",
                "checkpoint", "workflow", "agent",
                "architecture", "use case", "tools", "memory",
            )
        ):
            score += 8

        if any(
            term in title
            for term in (
                "contributing", "contributors", "changelog",
                "release notes", "roadmap",
            )
        ):
            score -= 30

        return score

    @staticmethod
    def _is_english_evidence(item: dict) -> bool:
        """Reject non-English or mixed-language supporting sentences."""
        if not isinstance(item, dict):
            return False
        sentence = item.get("supporting_evidence", "")
        return EvidenceExtractor.is_english_text(sentence)

    @staticmethod
    def _build_source_reference(
        source_id: int,
        framework: str,
        original_source: dict,
    ) -> dict:

        return {
            "id": source_id,
            "framework": framework,
            "title": original_source.get("title", "Untitled source"),
            "url": original_source.get("url", ""),
        }

    @staticmethod
    def _clean_evidence_text(value) -> str:
        """Normalize evidence text and remove residual Markdown markup."""

        if not isinstance(value, str):
            return ""

        value = (
            value
            .replace("\\r\\n", " ")
            .replace("\\n", " ")
            .replace("\\r", " ")
            .replace("\\t", " ")
        )

        value = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", value)

        value = re.sub(
            r"\[([^\]]+)\]\((?:https?://|/)[^)]*\)",
            r"\1",
            value,
        )

        value = re.sub(r"<[^>]+>", " ", value)

        return re.sub(r"\s+", " ", value).strip()

    @staticmethod
    def _contains_topic_keyword(
        evidence_text: str,
        keywords: tuple,
    ) -> bool:
        """Match whole words and phrases rather than arbitrary substrings."""

        if not isinstance(evidence_text, str):
            return False

        text = evidence_text.lower()

        for keyword in keywords:
            normalized_keyword = str(keyword).strip().lower()

            if not normalized_keyword:
                continue

            pattern = (
                r"(?<![a-z0-9])"
                + re.escape(normalized_keyword).replace(r"\ ", r"\s+")
                + r"(?![a-z0-9])"
            )

            if re.search(pattern, text):
                return True

        return False

    @staticmethod
    def _contains_unnegated_topic_keyword(
        evidence_text: str,
        keywords: tuple,
    ) -> bool:
        """Match topic keywords only when they are not directly negated."""

        if not isinstance(evidence_text, str):
            return False

        text = evidence_text.lower()

        for keyword in keywords:
            normalized_keyword = str(keyword).strip().lower()

            if not normalized_keyword:
                continue

            pattern = (
                r"(?<![a-z0-9])"
                + re.escape(normalized_keyword).replace(r"\ ", r"\s+")
                + r"(?![a-z0-9])"
            )

            for match in re.finditer(pattern, text):
                if not EvidenceExtractor._is_keyword_negated(
                    text, match.start()
                ):
                    return True

        return False

    @staticmethod
    def _contains_application_use_case(text: str) -> bool:
        """
        Detect application descriptions that provide actual use-case
        context, rather than treating every mention of 'application'
        as a use case.
        """

        if not isinstance(text, str):
            return False

        text = text.lower()

        patterns = (
            r"\b(?:build|building|create|creating|develop|developing)"
            r"\b.{0,100}\bapplications?\b",

            r"\bapplications?\b.{0,100}"
            r"\b(?:agents|workflows|automation|conversations|tasks)\b",

            r"\b(?:agents|workflows|automation|conversations)"
            r"\b.{0,100}\bapplications?\b",
        )

        for pattern in patterns:
            for match in re.finditer(pattern, text):
                if not EvidenceExtractor._is_keyword_negated(
                    text, match.start()
                ):
                    return True

        return False

    def _sentence_established_topics(
        self,
        sentence: str,
        candidate_topics: list[str] | None = None,
    ) -> list[str]:
        """
        Return all topics legitimately established by a single English sentence.

        One supporting sentence can establish multiple topics only when it
        provides unnegated, topic-specific evidence signals for each topic.
        """
        cleaned = self._clean_evidence_text(sentence)
        if not cleaned or not EvidenceExtractor.is_english_text(cleaned):
            return []

        topics_to_check = (
            candidate_topics
            if candidate_topics is not None
            else list(self.TOPIC_EVIDENCE_KEYWORDS.keys())
        )
        established = []

        for topic in topics_to_check:
            keywords = self.TOPIC_EVIDENCE_KEYWORDS.get(topic, ())
            if self._contains_unnegated_topic_keyword(cleaned, keywords):
                established.append(topic)
                continue
            if (
                topic == "Use cases"
                and self._contains_application_use_case(cleaned)
            ):
                established.append(topic)

        return established

    def _evidence_establishes_topic(
        self,
        topic: str,
        evidence_items: list,
    ) -> bool:
        """
        Check whether framework-specific supporting sentences establish a topic.

        Only the supporting_evidence sentence is evaluated so that an
        extractor's feature label cannot falsely mark a topic as covered.
        """

        for item in evidence_items:

            if not isinstance(item, dict):
                continue

            sentence = item.get("supporting_evidence", "")
            if topic in self._sentence_established_topics(
                sentence, candidate_topics=[topic]
            ):
                return True

        return False

    def _normalize_evidence_feature(
        self,
        feature: str,
        supporting_evidence: str,
    ) -> str:
        """
        Correct a known Human-in-the-loop classification false positive.

        An occurrence of 'interrupt' in a persistence/checkpoint sentence
        is not enough to establish human involvement.
        """

        cleaned_feature = self._clean_evidence_text(feature)

        if cleaned_feature.lower() not in {
            "human-in-the-loop",
            "human in the loop",
        }:
            return cleaned_feature

        sentence = self._clean_evidence_text(
            supporting_evidence
        )

        human_signals = self.TOPIC_EVIDENCE_KEYWORDS[
            "Human-in-the-loop"
        ]

        has_human_signal = self._contains_topic_keyword(
            sentence,
            human_signals,
        )

        persistence_signals = self.TOPIC_EVIDENCE_KEYWORDS[
            "Persistence"
        ]

        has_persistence_signal = self._contains_topic_keyword(
            sentence,
            persistence_signals,
        )

        if has_persistence_signal and not has_human_signal:
            return "Persistence"

        return cleaned_feature

    def _find_evidence_gaps(
        self,
        user_query: str,
        evidence_items: list,
    ) -> list[str]:
        """
        Identify requested topics not established by framework-specific
        validated evidence.

        A topic is considered covered only when its stricter evidence
        signals are found in at least one validated finding.
        """

        query = user_query.lower()
        gaps = []

        for topic, keywords in self.TOPIC_KEYWORDS.items():

            requested = self._contains_topic_keyword(
                query,
                keywords,
            )

            if not requested:
                continue

            established = self._evidence_establishes_topic(
                topic,
                evidence_items,
            )

            if not established:
                gaps.append(topic)

        return gaps

    def _build_framework_section(
        self,
        framework: str,
        evidence_items: list,
        user_query: str,
    ) -> str:
        """Build a framework report using validated evidence only."""

        lines = [
            f"## {framework}",
            "",
            "### Evidence-supported findings",
            "",
        ]

        if not evidence_items:
            lines.append("No validated evidence was retrieved.")

        else:
            displayed_index = 0

            for item in evidence_items:

                feature = self._clean_evidence_text(
                    item.get("feature", "")
                )

                supporting_evidence = self._clean_evidence_text(
                    item.get("supporting_evidence", "")
                )

                source_id = item.get("source_id")

                if not supporting_evidence:
                    continue

                displayed_index += 1

                if feature:
                    lines.append(f"**{displayed_index}. {feature}**")
                    lines.append("")

                lines.append(
                    f"> {supporting_evidence} [S{source_id}]"
                )
                lines.append("")

        gaps = self._find_evidence_gaps(user_query, evidence_items)

        lines.extend([
            "### Evidence gaps",
            "",
        ])

        if gaps:
            for gap in gaps:
                lines.append(
                    f"- **{gap}:** Not established by "
                    "the retrieved evidence."
                )
        else:
            lines.append(
                "No additional requested topic gaps were "
                "identified by the topic-specific evidence check."
            )

        lines.append("")

        return "\n".join(lines)

    def _build_summary_table(
        self,
        target_frameworks: list,
        framework_evidence: dict,
        user_query: str,
    ) -> str:
        """Build a comparison table without LLM-generated claims."""

        lines = [
            "## Summary Table",
            "",
            "| Framework | Evidence-supported capabilities | Evidence gaps |",
            "|---|---|---|",
        ]

        requested_topics = self._detect_requested_topics(user_query)

        for framework in target_frameworks:

            items = framework_evidence[framework]

            capabilities = {
                self._clean_evidence_text(item.get("feature", ""))
                for item in items
                if self._clean_evidence_text(item.get("feature", ""))
            }
            for topic in requested_topics:
                if self._evidence_establishes_topic(topic, items):
                    capabilities.add(topic)

            features = sorted(capabilities)
            gaps = self._find_evidence_gaps(user_query, items)

            feature_text = (
                ", ".join(features)
                if features
                else "No validated capabilities"
            )

            gap_text = (
                ", ".join(gaps)
                if gaps
                else "No additional requested topic gaps identified"
            )

            feature_text = feature_text.replace("|", "\\|")
            gap_text = gap_text.replace("|", "\\|")

            lines.append(
                f"| {framework} | {feature_text} | {gap_text} |"
            )

        lines.append("")

        return "\n".join(lines)

    def _build_deterministic_report(
        self,
        user_query: str,
        target_frameworks: list,
        framework_evidence: dict,
        sources: list,
    ) -> str:
        """Generate a report using validated evidence and source references."""

        is_comparison = len(target_frameworks) > 1

        if is_comparison:
            title = "# Evidence-Based Framework Comparison"
        else:
            title = f"# {target_frameworks[0]} Research Report"

        sections = [
            title,
            "",
            f"**Research query:** {user_query}",
            "",
            (
                "This report is generated from validated supporting "
                "sentences retrieved from official documentation. "
                "It does not add technical claims beyond that evidence."
            ),
            "",
        ]

        for framework in target_frameworks:
            sections.append(
                self._build_framework_section(
                    framework=framework,
                    evidence_items=framework_evidence[framework],
                    user_query=user_query,
                )
            )

        if is_comparison:
            sections.append(
                self._build_summary_table(
                    target_frameworks=target_frameworks,
                    framework_evidence=framework_evidence,
                    user_query=user_query,
                )
            )

        sections.extend([
            "## Conclusion",
            "",
            (
                "The findings above represent only the capabilities "
                "described by the retrieved and validated official "
                "documentation sentences."
            ),
            "",
            (
                "The evidence gaps indicate requested topics for which "
                "the retrieved evidence did not contain sufficient "
                "topic-specific signals. They should not be interpreted "
                "as proof that a framework lacks those capabilities."
            ),
            "",
        ])

        if is_comparison:
            sections.append(
                "A reliable overall framework ranking cannot be "
                "established from this evidence alone."
            )

        sections.extend([
            "",
            "## References",
            "",
        ])

        for source in sources:
            sections.append(f"[S{source['id']}] {source['title']}")
            sections.append(source["url"])
            sections.append(f"Framework: {source['framework']}")
            sections.append("")

        return "\n".join(sections).strip()

    async def _extract_validated_evidence(
        self,
        official_results: list,
        user_query: str,
    ) -> list:
        """Pass the query to extractors that support it."""

        extract_method = self.evidence_extractor.extract

        try:
            parameters = inspect.signature(extract_method).parameters

            supports_query = (
                "user_query" in parameters
                or any(
                    parameter.kind == inspect.Parameter.VAR_KEYWORD
                    for parameter in parameters.values()
                )
            )

        except (TypeError, ValueError):
            supports_query = False

        if supports_query:
            return await extract_method(
                official_results,
                user_query=user_query,
            )

        return await extract_method(official_results)

    @classmethod
    def _detect_requested_topics(cls, user_query: str) -> list[str]:
        """Identify requested topics using TOPIC_KEYWORDS."""

        query = user_query.lower()
        return [
            topic
            for topic, keywords in cls.TOPIC_KEYWORDS.items()
            if cls._contains_topic_keyword(query, keywords)
        ]

    async def _search_sources(
        self,
        query: str,
        max_results: int,
        frameworks: list[str] | None = None,
        topics: list[str] | None = None,
    ) -> list[dict]:
        """Call web_search_service.search, passing optional targeting args when supported."""

        search_method = self.web_search_service.search
        kwargs: dict = {
            "query": query,
            "max_results": max_results,
        }

        try:
            parameters = inspect.signature(search_method).parameters
            accepts_var_kw = any(
                parameter.kind == inspect.Parameter.VAR_KEYWORD
                for parameter in parameters.values()
            )
            if frameworks is not None and (accepts_var_kw or "frameworks" in parameters):
                kwargs["frameworks"] = frameworks
            if topics is not None and (accepts_var_kw or "topics" in parameters):
                kwargs["topics"] = topics
        except (TypeError, ValueError):
            pass

        results = await search_method(**kwargs)
        return results if isinstance(results, list) else []

    def _filter_and_score_results(
        self,
        search_results: list,
        target_frameworks: list[str],
        user_query: str,
        seen_urls: set[str] | None = None,
    ) -> tuple[list[dict], int]:
        """Filter official, non-archived, relevant sources and score them."""

        if seen_urls is None:
            seen_urls = set()

        approved_results = []
        rejected_sources = 0

        for result in search_results:
            if not isinstance(result, dict):
                rejected_sources += 1
                continue

            normalized_url = self._normalize_url(result.get("url", ""))
            if normalized_url and normalized_url in seen_urls:
                continue

            framework = self._get_source_framework(result.get("url", ""))
            if not framework or framework not in target_frameworks:
                rejected_sources += 1
                continue

            if (
                framework == "AutoGen"
                and self._is_archived_autogen_source(result)
            ):
                logger.info(
                    "Rejected archived AutoGen source",
                    extra={
                        "event": "archived_autogen_rejected",
                        "url": result.get("url"),
                    },
                )
                rejected_sources += 1
                continue

            if not self._is_source_relevant_to_framework(result, framework):
                logger.info(
                    "Rejected cross-framework source",
                    extra={
                        "event": "cross_framework_source_rejected",
                        "framework": framework,
                        "url": result.get("url"),
                    },
                )
                rejected_sources += 1
                continue

            prepared_result = result.copy()
            prepared_result["framework"] = framework
            prepared_result["content"] = self._prepare_source_content(
                result.get("content", "")
            )

            if not prepared_result["content"].strip():
                rejected_sources += 1
                logger.debug(
                    "Rejected source with no usable documentation content",
                    extra={
                        "event": "empty_source_rejected",
                        "framework": framework,
                        "url": result.get("url"),
                    },
                )
                continue

            prepared_result["_source_priority"] = self._source_priority(
                prepared_result,
                framework,
                user_query,
            )

            if normalized_url:
                seen_urls.add(normalized_url)
            approved_results.append(prepared_result)

        return approved_results, rejected_sources

    @classmethod
    def _build_framework_fallback_query(
        cls,
        framework: str,
        user_query: str,
        requested_topics: list[str],
    ) -> str:
        """Build a framework-specific fallback query without other framework names."""
        framework_patterns = {
            "LangGraph": r"\blang[\s-]?graph\b",
            "CrewAI": r"\bcrew[\s-]?ai\b",
            "AutoGen": r"\bauto[\s-]?gen\b",
        }
        cleaned = user_query
        for other_fw, pattern in framework_patterns.items():
            if other_fw != framework:
                cleaned = re.sub(pattern, " ", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:")

        parts = [framework]
        topic_hint = " ".join(requested_topics[:6])
        if topic_hint:
            parts.append(topic_hint)
        if cleaned:
            parts.append(cleaned)
        parts.append("official documentation")
        return " ".join(parts)

    def _record_outcome(self, outcome: ResearchOutcome) -> ResearchOutcome:
        self.last_outcome = outcome
        logger.info(
            "Research execution classified",
            extra={
                "event": "research_completed",
                "status": outcome.status.value,
                "target_frameworks": outcome.target_frameworks,
                "frameworks_with_evidence": outcome.frameworks_with_evidence,
                "missing_frameworks": outcome.missing_frameworks,
                "sources_count": outcome.sources_count,
                "evidence_count": outcome.evidence_count,
                "error": outcome.error,
            },
        )
        return outcome

    async def research(self, user_query: str) -> ResearchOutcome:
        """Execute research and return a classified ResearchOutcome."""

        if not isinstance(user_query, str) or not user_query.strip():
            return self._record_outcome(
                ResearchOutcome(
                    status=ResearchStatus.INSUFFICIENT_EVIDENCE,
                    report="Please provide a valid research query.",
                    user_query="",
                    error="Empty or invalid research query",
                )
            )

        user_query = user_query.strip()

        target_frameworks = self._detect_target_frameworks(user_query)
        requested_topics = self._detect_requested_topics(user_query)

        logger.info(
            "Starting research pipeline",
            extra={
                "event": "research_started",
                "target_frameworks": target_frameworks,
                "requested_topics": requested_topics,
            },
        )

        initial_max_results = max(8, len(target_frameworks) * 4)
        try:
            search_results = await self._search_sources(
                query=user_query,
                max_results=initial_max_results,
                frameworks=target_frameworks,
                topics=requested_topics,
            )
        except Exception as exc:
            logger.error(
                "Initial web search failed",
                extra={
                    "event": "research_search_failed",
                    "target_frameworks": target_frameworks,
                    "error": str(exc),
                },
            )
            return self._record_outcome(
                ResearchOutcome(
                    status=ResearchStatus.SEARCH_FAILURE,
                    report=(
                        "Research search failed: unable to retrieve "
                        f"documentation sources ({exc})."
                    ),
                    user_query=user_query,
                    target_frameworks=target_frameworks,
                    missing_frameworks=list(target_frameworks),
                    error=str(exc),
                )
            )

        seen_urls: set[str] = set()
        approved_results, rejected_sources = self._filter_and_score_results(
            search_results=search_results,
            target_frameworks=target_frameworks,
            user_query=user_query,
            seen_urls=seen_urls,
        )

        # Ensure every requested framework has targeted search coverage
        # when the initial search does not retrieve official sources for it.
        covered_source_frameworks = {
            result["framework"] for result in approved_results
        }
        missing_source_frameworks = [
            framework
            for framework in target_frameworks
            if framework not in covered_source_frameworks
        ]

        fallback_failed_frameworks: dict[str, str] = {}
        if missing_source_frameworks:
            fallback_tasks = [
                self._search_sources(
                    query=self._build_framework_fallback_query(
                        framework=framework,
                        user_query=user_query,
                        requested_topics=requested_topics,
                    ),
                    max_results=8,
                    frameworks=[framework],
                    topics=requested_topics,
                )
                for framework in missing_source_frameworks
            ]
            fallback_responses = await asyncio.gather(
                *fallback_tasks,
                return_exceptions=True,
            )

            for framework, response in zip(
                missing_source_frameworks, fallback_responses
            ):
                if isinstance(response, Exception):
                    fallback_failed_frameworks[framework] = str(response)
                    logger.warning(
                        "Fallback search failed for framework",
                        extra={
                            "event": "fallback_search_failed",
                            "framework": framework,
                            "error": str(response),
                        },
                    )
                    continue
                if not response:
                    continue
                extra_approved, extra_rejected = self._filter_and_score_results(
                    search_results=response,
                    target_frameworks=target_frameworks,
                    user_query=user_query,
                    seen_urls=seen_urls,
                )
                approved_results.extend(extra_approved)
                rejected_sources += extra_rejected

        if not search_results and not approved_results:
            if fallback_failed_frameworks:
                error_detail = "; ".join(
                    f"{fw}: {err}"
                    for fw, err in fallback_failed_frameworks.items()
                )
                return self._record_outcome(
                    ResearchOutcome(
                        status=ResearchStatus.SEARCH_FAILURE,
                        report=(
                            "Research search failed: unable to retrieve "
                            f"documentation sources ({error_detail})."
                        ),
                        user_query=user_query,
                        target_frameworks=target_frameworks,
                        missing_frameworks=list(target_frameworks),
                        error=error_detail,
                    )
                )
            return self._record_outcome(
                ResearchOutcome(
                    status=ResearchStatus.INSUFFICIENT_EVIDENCE,
                    report="No relevant research sources were found.",
                    user_query=user_query,
                    target_frameworks=target_frameworks,
                    missing_frameworks=list(target_frameworks),
                )
            )

        approved_results.sort(
            key=lambda result: result["_source_priority"],
            reverse=True,
        )

        official_results = approved_results

        per_framework_sources = {
            framework: [
                result
                for result in official_results
                if result["framework"] == framework
            ]
            for framework in target_frameworks
        }
        logger.info(
            "Filtered and scored official sources",
            extra={
                "event": "sources_filtered",
                "approved_count": len(official_results),
                "rejected_count": rejected_sources,
                "per_framework_counts": {
                    fw: len(items)
                    for fw, items in per_framework_sources.items()
                },
            },
        )
        for framework, framework_sources in per_framework_sources.items():
            for result in framework_sources:
                logger.debug(
                    "Approved official source priority",
                    extra={
                        "event": "source_scored",
                        "framework": framework,
                        "priority": result["_source_priority"],
                        "url": result.get("url"),
                    },
                )

        if not official_results:
            if fallback_failed_frameworks:
                error_detail = "; ".join(
                    f"{fw}: {err}"
                    for fw, err in fallback_failed_frameworks.items()
                )
                return self._record_outcome(
                    ResearchOutcome(
                        status=ResearchStatus.SEARCH_FAILURE,
                        report=(
                            "Research search failed: unable to retrieve "
                            f"approved official documentation sources ({error_detail})."
                        ),
                        user_query=user_query,
                        target_frameworks=target_frameworks,
                        missing_frameworks=list(target_frameworks),
                        error=error_detail,
                    )
                )
            return self._record_outcome(
                ResearchOutcome(
                    status=ResearchStatus.INSUFFICIENT_EVIDENCE,
                    report=(
                        "I couldn't find sufficient relevant information "
                        "in the approved official documentation sources. "
                        "Please try a more specific research query."
                    ),
                    user_query=user_query,
                    target_frameworks=target_frameworks,
                    missing_frameworks=list(target_frameworks),
                )
            )

        logger.info(
            "Starting structured evidence extraction",
            extra={
                "event": "evidence_extraction_started",
                "source_count": len(official_results),
            },
        )

        try:
            validated_evidence = await self._extract_validated_evidence(
                official_results,
                user_query,
            )
        except Exception as exc:
            logger.error(
                "Evidence extraction failed",
                extra={
                    "event": "extraction_failed",
                    "error": str(exc),
                },
            )
            return self._record_outcome(
                ResearchOutcome(
                    status=ResearchStatus.EXTRACTION_FAILURE,
                    report=(
                        "Research extraction failed: unable to extract evidence "
                        f"from the retrieved official documentation ({exc})."
                    ),
                    user_query=user_query,
                    target_frameworks=target_frameworks,
                    missing_frameworks=list(target_frameworks),
                    sources_count=len(official_results),
                    error=str(exc),
                )
            )

        if not isinstance(validated_evidence, list) or (
            validated_evidence
            and not any(isinstance(item, dict) for item in validated_evidence)
        ):
            logger.error(
                "Evidence extractor returned malformed output",
                extra={
                    "event": "extraction_malformed_output",
                    "output_type": type(validated_evidence).__name__,
                },
            )
            return self._record_outcome(
                ResearchOutcome(
                    status=ResearchStatus.EXTRACTION_FAILURE,
                    report=(
                        "Research extraction failed: evidence extractor "
                        "returned an unexpected output format."
                    ),
                    user_query=user_query,
                    target_frameworks=target_frameworks,
                    missing_frameworks=list(target_frameworks),
                    sources_count=len(official_results),
                    error="Malformed evidence extractor output",
                )
            )

        # If any framework had sources that yielded zero validated evidence,
        # run one targeted follow-up search for that framework and re-extract.
        frameworks_with_valid = {
            item.get("framework")
            for item in validated_evidence
            if isinstance(item, dict)
        }
        empty_evidence_frameworks = [
            framework
            for framework in target_frameworks
            if framework not in frameworks_with_valid
            and framework not in missing_source_frameworks
        ]

        if empty_evidence_frameworks:
            topic_hint = " ".join(requested_topics[:6]) or "architecture features use cases"
            retry_tasks = [
                self._search_sources(
                    query=f"{framework} {topic_hint} official documentation",
                    max_results=8,
                    frameworks=[framework],
                    topics=requested_topics,
                )
                for framework in empty_evidence_frameworks
            ]
            retry_responses = await asyncio.gather(
                *retry_tasks,
                return_exceptions=True,
            )
            added_new_sources = False
            for framework, response in zip(
                empty_evidence_frameworks, retry_responses
            ):
                if isinstance(response, Exception):
                    fallback_failed_frameworks[framework] = str(response)
                    logger.warning(
                        "Retry search failed for framework",
                        extra={
                            "event": "retry_search_failed",
                            "framework": framework,
                            "error": str(response),
                        },
                    )
                    continue
                if not response:
                    continue
                extra_approved, extra_rejected = self._filter_and_score_results(
                    search_results=response,
                    target_frameworks=target_frameworks,
                    user_query=user_query,
                    seen_urls=seen_urls,
                )
                if extra_approved:
                    approved_results.extend(extra_approved)
                    added_new_sources = True
                rejected_sources += extra_rejected

            if added_new_sources:
                approved_results.sort(
                    key=lambda result: result["_source_priority"],
                    reverse=True,
                )
                official_results = approved_results
                try:
                    validated_evidence = await self._extract_validated_evidence(
                        official_results,
                        user_query,
                    )
                except Exception as exc:
                    logger.error(
                        "Retry evidence extraction failed",
                        extra={
                            "event": "retry_extraction_failed",
                            "error": str(exc),
                        },
                    )
                    return self._record_outcome(
                        ResearchOutcome(
                            status=ResearchStatus.EXTRACTION_FAILURE,
                            report=(
                                "Research extraction failed: unable to extract "
                                f"evidence from the retrieved official documentation ({exc})."
                            ),
                            user_query=user_query,
                            target_frameworks=target_frameworks,
                            missing_frameworks=list(target_frameworks),
                            sources_count=len(official_results),
                            error=str(exc),
                        )
                    )
                if not isinstance(validated_evidence, list) or (
                    validated_evidence
                    and not any(isinstance(item, dict) for item in validated_evidence)
                ):
                    return self._record_outcome(
                        ResearchOutcome(
                            status=ResearchStatus.EXTRACTION_FAILURE,
                            report=(
                                "Research extraction failed: evidence extractor "
                                "returned an unexpected output format."
                            ),
                            user_query=user_query,
                            target_frameworks=target_frameworks,
                            missing_frameworks=list(target_frameworks),
                            sources_count=len(official_results),
                            error="Malformed evidence extractor output",
                        )
                    )

        if not validated_evidence:
            return self._record_outcome(
                ResearchOutcome(
                    status=ResearchStatus.INSUFFICIENT_EVIDENCE,
                    report=(
                        "The official documentation sources were found, "
                        "but no sufficiently verifiable evidence could be "
                        "extracted. Please try a more specific research query."
                    ),
                    user_query=user_query,
                    target_frameworks=target_frameworks,
                    missing_frameworks=list(target_frameworks),
                    sources_count=len(official_results),
                )
            )

        logger.info(
            "Validated research evidence retrieved",
            extra={
                "event": "evidence_extraction_completed",
                "validated_count": len(validated_evidence),
            },
        )

        source_lookup = {}

        for result in official_results:

            normalized_url = self._normalize_url(
                result.get("url", "")
            )

            if normalized_url:
                source_lookup[normalized_url] = result

        framework_evidence = {
            framework: []
            for framework in target_frameworks
        }

        sources = []
        source_id_map = {}
        seen_evidence = set()

        for item in validated_evidence:

            if not isinstance(item, dict):
                continue

            source_url = item.get("source_url")
            normalized_url = self._normalize_url(source_url)

            if not normalized_url:
                continue

            original_source = source_lookup.get(normalized_url)

            if not original_source:
                continue

            framework = original_source.get("framework")

            if framework not in framework_evidence:
                continue

            if item.get("framework") != framework:
                continue

            if not self._is_english_evidence(item):
                continue

            supporting_evidence = self._clean_evidence_text(
                item.get("supporting_evidence", "")
            )

            if not supporting_evidence:
                continue

            feature = self._normalize_evidence_feature(
                item.get("feature", ""),
                supporting_evidence,
            )

            # Deduplicate identical evidence across different URLs or feature labels.
            duplicate_key = (
                framework.strip().lower(),
                supporting_evidence.strip().lower(),
            )

            if duplicate_key in seen_evidence:
                continue

            seen_evidence.add(duplicate_key)

            if normalized_url not in source_id_map:

                source_id = len(sources) + 1
                source_id_map[normalized_url] = source_id

                sources.append(
                    self._build_source_reference(
                        source_id,
                        framework,
                        original_source,
                    )
                )

            source_id = source_id_map[normalized_url]

            framework_evidence[framework].append({
                "source_id": source_id,
                "feature": feature or "Documented finding",
                "supporting_evidence": supporting_evidence,
            })

        missing_frameworks = [
            framework
            for framework in target_frameworks
            if not framework_evidence[framework]
        ]

        frameworks_with_evidence = [
            framework
            for framework in target_frameworks
            if framework_evidence[framework]
        ]

        logger.info(
            "Framework evidence coverage evaluated",
            extra={
                "event": "framework_coverage_evaluated",
                "frameworks_with_evidence": frameworks_with_evidence,
                "missing_frameworks": missing_frameworks,
            },
        )

        total_evidence = sum(
            len(items) for items in framework_evidence.values()
        )

        if missing_frameworks:
            failed_missing = {
                fw: fallback_failed_frameworks[fw]
                for fw in missing_frameworks
                if fw in fallback_failed_frameworks
            }
            if failed_missing:
                error_detail = "; ".join(
                    f"{fw}: {err}" for fw, err in failed_missing.items()
                )
                return self._record_outcome(
                    ResearchOutcome(
                        status=ResearchStatus.SEARCH_FAILURE,
                        report=(
                            "Research search failed while retrieving official "
                            "documentation for part of the requested scope "
                            f"({error_detail})."
                        ),
                        user_query=user_query,
                        target_frameworks=target_frameworks,
                        frameworks_with_evidence=frameworks_with_evidence,
                        missing_frameworks=missing_frameworks,
                        sources_count=len(official_results),
                        evidence_count=total_evidence,
                        error=error_detail,
                    )
                )

            available = (
                ", ".join(frameworks_with_evidence)
                if frameworks_with_evidence
                else "None"
            )

            missing = ", ".join(missing_frameworks)

            return self._record_outcome(
                ResearchOutcome(
                    status=ResearchStatus.INSUFFICIENT_EVIDENCE,
                    report=(
                        "A complete research response cannot be generated "
                        "because validated official evidence is missing "
                        "for part of the requested scope.\n\n"
                        f"Frameworks with validated evidence: {available}\n"
                        f"Frameworks without validated evidence: {missing}\n\n"
                        "Please retrieve additional official documentation "
                        "before generating a complete comparison."
                    ),
                    user_query=user_query,
                    target_frameworks=target_frameworks,
                    frameworks_with_evidence=frameworks_with_evidence,
                    missing_frameworks=missing_frameworks,
                    sources_count=len(official_results),
                    evidence_count=total_evidence,
                )
            )

        logger.info(
            "Generating deterministic evidence-based report",
            extra={
                "event": "report_generation_started",
                "target_frameworks": target_frameworks,
                "sources_count": len(sources),
                "evidence_count": total_evidence,
            },
        )

        report = self._build_deterministic_report(
            user_query=user_query,
            target_frameworks=target_frameworks,
            framework_evidence=framework_evidence,
            sources=sources,
        )

        return self._record_outcome(
            ResearchOutcome(
                status=ResearchStatus.SUCCESS,
                report=report,
                user_query=user_query,
                target_frameworks=target_frameworks,
                frameworks_with_evidence=frameworks_with_evidence,
                missing_frameworks=[],
                sources_count=len(sources),
                evidence_count=total_evidence,
            )
        )

    async def process(self, user_query: str) -> str:
        outcome = await self.research(user_query)
        return outcome.report
