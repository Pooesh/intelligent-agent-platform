
import ast
import logging
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.agents.research.evidence_extractor import EvidenceExtractor
from app.agents.research_agent import ResearchAgent, ResearchStatus
from app.services.web_search_service import WebSearchError, WebSearchService


def _make_agent() -> ResearchAgent:
    agent = ResearchAgent.__new__(ResearchAgent)
    agent.evidence_extractor = EvidenceExtractor()
    return agent


def test_r1_feature_label_alone_does_not_establish_topic():
    agent = _make_agent()

    evidence = [
        {
            "feature": "Tool integration",
            "supporting_evidence": "CrewAI provides configurable tools for agents.",
        },
        {
            "feature": "Human-in-the-loop",
            "supporting_evidence": "LangGraph can interrupt execution at a checkpoint.",
        },
        {
            "feature": "Architecture",
            "supporting_evidence": "AutoGen is an event-driven programming framework.",
        },
        {
            "feature": "Workflow execution",
            "supporting_evidence": "CrewAI workflows define an entrypoint for tasks.",
        },
        {
            "feature": "Use cases",
            "supporting_evidence": "LangGraph is a Python library for developers.",
        },
    ]

    for topic in (
        "Tool integration",
        "Human-in-the-loop",
        "Architecture",
        "Workflow execution",
        "Use cases",
    ):
        assert not agent._evidence_establishes_topic(topic, evidence), (
            f"{topic} should not be established solely by its feature label"
        )

    gaps = agent._find_evidence_gaps(
        "Explain architecture, tool integration, human-in-the-loop, workflow execution, and use cases.",
        evidence,
    )
    assert set(gaps) == {
        "Architecture",
        "Tool integration",
        "Human-in-the-loop",
        "Workflow execution",
        "Use cases",
    }


def test_r1_supporting_sentence_signals_establish_topics():
    agent = _make_agent()

    evidence = [
        {
            "feature": "Other",
            "supporting_evidence": "LangGraph uses a graph-based architecture to coordinate agents.",
        },
        {
            "feature": "Other",
            "supporting_evidence": "LangGraph supports tool calling across agent steps.",
        },
        {
            "feature": "Other",
            "supporting_evidence": "LangGraph can pause for human approval before continuing.",
        },
        {
            "feature": "Other",
            "supporting_evidence": "CrewAI supports workflow orchestration across multiple tasks.",
        },
        {
            "feature": "Other",
            "supporting_evidence": "CrewAI is used for customer support and automated research.",
        },
    ]

    gaps = agent._find_evidence_gaps(
        "Explain architecture, tool integration, human-in-the-loop, workflow execution, and use cases.",
        evidence,
    )
    assert gaps == []


def test_r2_consistent_official_source_validation():
    agent = _make_agent()
    extractor = agent.evidence_extractor

    cases = [
        ("https://docs.langchain.com/oss/python/langgraph/overview", "LangGraph"),
        ("https://docs.langchain.com/oss/javascript/langgraph/overview", "LangGraph"),
        ("https://docs.langchain.com/oss/python/langchain/overview", None),
        ("https://docs.langchain.com/oss/python/langgraph/migration/v1", None),
        ("https://docs.crewai.com/concepts/agents", "CrewAI"),
        ("https://docs.crewai.com/migrating-from/langchain", None),
        ("https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/index.html", "AutoGen"),
        ("https://microsoft.github.io/autogen/0.2/docs/Getting-Started", None),
        ("https://microsoft.github.io/autogen-extra/docs/index.html", None),
        ("https://github.com/langchain-ai/langgraph", "LangGraph"),
        ("https://github.com/langchain-ai/langgraph/blob/main/README.md", "LangGraph"),
        ("https://github.com/crewaiinc/crewai/blob/main/README.rst", "CrewAI"),
        ("https://github.com/microsoft/autogen", "AutoGen"),
        ("https://github.com/langchain-ai/langgraph/issues/123", None),
        ("https://github.com/langchain-ai/langgraph/blob/main/CHANGELOG.md", None),
        ("http://docs.crewai.com/concepts/agents", None),
    ]

    for url, expected in cases:
        result = {"url": url, "title": "Docs", "content": "Official documentation."}
        agent_fw = agent._get_source_framework(url)
        extractor_fw = extractor._get_framework(result)

        assert agent_fw == expected, f"ResearchAgent mismatch for {url}: {agent_fw} != {expected}"
        assert extractor_fw == expected, f"EvidenceExtractor mismatch for {url}: {extractor_fw} != {expected}"

        if expected is not None:
            assert extractor._source_is_official(result, expected)
        else:
            for fw in EvidenceExtractor.FRAMEWORKS:
                assert not extractor._source_is_official(result, fw)


@pytest.mark.anyio
async def test_r3_fallback_searches_missing_frameworks():
    agent = _make_agent()
    search_calls = []

    class StubSearchService:
        async def search(self, query: str, max_results: int = 5):
            search_calls.append((query, max_results))
            if "CrewAI" in query and "LangGraph" not in query:
                return [
                    {
                        "title": "CrewAI Agents",
                        "url": "https://docs.crewai.com/concepts/agents",
                        "content": (
                            "CrewAI provides role-based agents that collaborate "
                            "through structured task execution workflows."
                        ),
                    }
                ]
            if "AutoGen" in query and "LangGraph" not in query:
                return [
                    {
                        "title": "AutoGen AgentChat",
                        "url": "https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/index.html",
                        "content": (
                            "AutoGen supports multi-agent collaboration with "
                            "asynchronous message passing between agents."
                        ),
                    }
                ]
            return [
                {
                    "title": "LangGraph Overview",
                    "url": "https://docs.langchain.com/oss/python/langgraph/overview",
                    "content": (
                        "LangGraph uses a graph-based architecture to manage "
                        "stateful multi-agent workflows."
                    ),
                }
            ]

    agent.web_search_service = StubSearchService()

    report = await agent.process(
        "Compare LangGraph, CrewAI, and AutoGen architectures."
    )

    assert "# Evidence-Based Framework Comparison" in report
    assert "## LangGraph" in report
    assert "## CrewAI" in report
    assert "## AutoGen" in report
    assert len(search_calls) == 3
    assert all(max_res >= 8 for _, max_res in search_calls)


@pytest.mark.anyio
async def test_r3_web_search_service_targets_requested_frameworks_and_topics():
    service = WebSearchService.__new__(WebSearchService)
    captured_calls = []

    async def fake_search_one(query: str, max_results: int, domains=None):
        captured_calls.append(
            {"query": query, "max_results": max_results, "domains": domains}
        )
        return []

    service._search_one = AsyncMock(side_effect=fake_search_one)

    await service.search(
        query="Explain LangGraph persistence",
        max_results=8,
        frameworks=["LangGraph"],
        topics=["Persistence"],
    )

    domain_queries = [c for c in captured_calls if c["domains"] is not None]
    assert domain_queries
    assert all("docs.langchain.com" in c["domains"] for c in domain_queries)
    assert all(c["max_results"] == 8 for c in captured_calls)
    assert any("Persistence" in c["query"] for c in domain_queries)


@pytest.mark.anyio
async def test_r4_candidate_selection_covers_all_requested_topics():
    agent = _make_agent()
    extractor = agent.evidence_extractor

    search_results = [
        {
            "title": "LangGraph Graph API",
            "url": "https://docs.langchain.com/oss/python/langgraph/graph-api",
            "content": (
                "LangGraph provides a graph-based architecture for building stateful agent systems. "
                "LangGraph uses runtime architecture primitives to coordinate complex execution. "
                "LangGraph enables multi-agent collaboration across specialized worker teams. "
                "LangGraph supports workflow execution for long-running enterprise automation. "
                "LangGraph coordinates workflow orchestration across parallel execution branches. "
                "LangGraph defines StateGraph to model stateful application execution graphs. "
                "LangGraph uses nodes to encapsulate discrete agent or tool computation steps. "
                "LangGraph connects computation steps with conditional edges to route control flow. "
                "LangGraph maintains shared state across every step of graph execution. "
                "LangGraph provides persistence through checkpointers that save and resume thread state. "
                "LangGraph supports streaming events and tokens during workflow execution. "
                "LangGraph is ideal for customer support and automated research applications."
            ),
        }
    ]

    user_query = (
        "Explain LangGraph architecture, including StateGraph, nodes, edges, "
        "shared state, persistence, streaming, and use cases."
    )

    evidence = await extractor.extract(search_results, user_query=user_query)
    assert evidence

    gaps = agent._find_evidence_gaps(user_query, evidence)
    assert gaps == [], f"Missed requested topics: {gaps}"


@pytest.mark.anyio
async def test_r5_distinct_technical_sentences_not_discarded_as_duplicates():
    extractor = EvidenceExtractor()

    search_results = [
        {
            "title": "LangGraph Memory",
            "url": "https://docs.langchain.com/oss/python/langgraph/memory",
            "content": (
                "LangGraph supports short-term memory for stateful multi-agent workflows across threads. "
                "LangGraph supports long-term memory for stateful multi-agent workflows across threads."
            ),
        },
        {
            "title": "LangGraph Streaming",
            "url": "https://docs.langchain.com/oss/python/langgraph/streaming",
            "content": (
                "LangGraph supports streaming tokens during stateful graph execution runs. "
                "LangGraph supports streaming events during stateful graph execution runs."
            ),
        },
        {
            "title": "LangGraph Graph API",
            "url": "https://docs.langchain.com/oss/python/langgraph/graph-api",
            "content": (
                "LangGraph uses nodes to execute computation steps inside a graph. "
                "LangGraph uses edges to route execution steps inside a graph."
            ),
        },
    ]

    evidence = await extractor.extract(
        search_results,
        user_query="Explain LangGraph memory, streaming, nodes, and edges.",
    )
    sentences = [item["supporting_evidence"] for item in evidence]

    assert any("short-term memory" in s for s in sentences)
    assert any("long-term memory" in s for s in sentences)
    assert any("streaming tokens" in s for s in sentences)
    assert any("streaming events" in s for s in sentences)
    assert any("nodes" in s.lower() for s in sentences)
    assert any("edges" in s.lower() for s in sentences)

    pos = "LangGraph persists thread state automatically when a checkpointer is configured."
    neg = "LangGraph does not persist thread state when a checkpointer is omitted."
    assert not extractor._is_near_duplicate(neg, [(pos, "Persistence")], feature="Persistence")


def test_r5_true_near_duplicates_are_still_rejected():
    extractor = EvidenceExtractor()

    base = "LangGraph supports checkpointing to persist state and resume execution."
    verb_swap = "LangGraph enables checkpointing to persist state and resume execution."
    subset = "LangGraph supports checkpointing to persist state and resume."

    assert extractor._is_near_duplicate(verb_swap, [(base, "Persistence")], feature="Persistence")
    assert extractor._is_near_duplicate(subset, [(base, "Persistence")], feature="Persistence")


@pytest.mark.anyio
async def test_r6_extraction_and_validation_handle_markdown_and_crawler_noise():
    extractor = EvidenceExtractor()

    search_results = [
        {
            "title": "LangGraph Graph API",
            "url": "https://docs.langchain.com/oss/python/langgraph/graph-api",
            "content": (
                "- LangGraph uses [StateGraph](https://docs.langchain.com/oss/python/langgraph/graph-api) "
                "to coordinate **stateful** multi-agent graph workflows.\n"
                "1. LangGraph supports ![badge](https://img.shields.io/badge.svg) checkpointing "
                "to persist state and resume execution.\n"
                "LangGraph enables <video src='demo.mp4'/> streaming events during stateful graph execution runs."
            ),
        }
    ]

    evidence = await extractor.extract(
        search_results,
        user_query="Explain LangGraph StateGraph, persistence, and streaming.",
    )

    assert len(evidence) == 3
    sentences = [item["supporting_evidence"] for item in evidence]
    assert any("StateGraph to coordinate stateful multi-agent graph workflows." in s for s in sentences)
    assert any("checkpointing to persist state and resume execution." in s for s in sentences)
    assert any("streaming events during stateful graph execution runs." in s for s in sentences)


@pytest.mark.anyio
async def test_r7_rejects_non_english_and_mixed_language_evidence():
    agent = _make_agent()
    extractor = agent.evidence_extractor

    non_english_or_mixed = [
        "LangGraph는 상태 기반 멀티 에이전트 워크플로우를 지원합니다.",
        "LangGraph supports stateful workflows 에이전트.",
        "LangGraph supports stateful workflows 用于构建多智能体系统.",
        "LangGraph supports stateful workflows для создания агентов.",
        "LangGraph est un framework pour construire des agents avec état.",
        "LangGraph supports stateful workflows pour les applications multi-agents.",
        "LangGraph supports stateful workflows für komplexe Anwendungen und Agenten.",
        "LangGraph permite construir aplicaciones con múltiples agentes y estado.",
        "LangGraph mendukung alur kerja stateful untuk membangun sistem agen.",
    ]

    for sentence in non_english_or_mixed:
        assert not EvidenceExtractor.is_english_text(sentence), (
            f"Should reject non-English/mixed sentence: {sentence}"
        )
        assert not agent._is_english_evidence({"supporting_evidence": sentence})

    english_sentences = [
        "LangGraph uses StateGraph for non-blocking stateful multi-agent workflows.",
        "CrewAI supports role-based agents, e.g. researchers, with naïve retry policies.",
        "AutoGen provides asynchronous message passing between specialized agents.",
    ]

    for sentence in english_sentences:
        assert EvidenceExtractor.is_english_text(sentence), (
            f"Should accept valid English sentence: {sentence}"
        )
        assert agent._is_english_evidence({"supporting_evidence": sentence})

    mixed_search_results = [
        {
            "title": "LangGraph Mixed Docs",
            "url": "https://docs.langchain.com/oss/python/langgraph/overview",
            "content": (
                "LangGraph supports stateful workflows pour les agents complexes. "
                "LangGraph supports stateful workflows 用于构建多智能体系统. "
                "LangGraph uses a graph-based architecture to coordinate stateful agent workflows."
            ),
        }
    ]

    extracted = await extractor.extract(
        mixed_search_results,
        user_query="Explain LangGraph architecture.",
    )
    assert len(extracted) == 1
    assert extracted[0]["supporting_evidence"] == (
        "LangGraph uses a graph-based architecture to coordinate stateful agent workflows."
    )


def test_r8_sentence_splitting_handles_abbreviations_versions_tech_names_and_punctuation():
    text = (
        "LangGraph supports e.g. StateGraph, i.e. stateful execution, vs. CrewAI (Fig. 1). "
        "AutoGen v0.4.0 requires Python 3.12. "
        "It integrates with Node.js and StateGraph.compile(). "
        'LangGraph docs state "Use StateGraph." '
        'Does it persist state? "Yes," the guide explains. '
        "1. LangGraph uses nodes for execution. 2. CrewAI uses crews for collaboration."
    )

    sentences = EvidenceExtractor._split_sentences(text)

    assert sentences == [
        "LangGraph supports e.g. StateGraph, i.e. stateful execution, vs. CrewAI (Fig. 1).",
        "AutoGen v0.4.0 requires Python 3.12.",
        "It integrates with Node.js and StateGraph.compile().",
        'LangGraph docs state "Use StateGraph."',
        "Does it persist state?",
        '"Yes," the guide explains.',
        "LangGraph uses nodes for execution.",
        "CrewAI uses crews for collaboration.",
    ]


@pytest.mark.anyio
async def test_r9_single_sentence_legitimately_establishes_multiple_topics():
    agent = _make_agent()
    extractor = agent.evidence_extractor

    multi_topic_sentence = (
        "LangGraph uses StateGraph with nodes and conditional edges to manage "
        "shared state and checkpoint persistence across workflows."
    )

    matched_features = extractor._infer_features(multi_topic_sentence)
    for expected in ("StateGraph", "Nodes", "Edges", "State management", "Persistence"):
        assert expected in matched_features

    evidence = [
        {
            "framework": "LangGraph",
            "feature": "StateGraph",
            "supporting_evidence": multi_topic_sentence,
        }
    ]

    query = (
        "Explain LangGraph StateGraph, nodes, edges, shared state, and persistence."
    )
    gaps = agent._find_evidence_gaps(query, evidence)
    assert gaps == []

    summary = agent._build_summary_table(
        target_frameworks=["LangGraph"],
        framework_evidence={"LangGraph": evidence},
        user_query=query,
    )
    assert "Persistence" in summary
    assert "No additional requested topic gaps identified" in summary

    negated_sentence = (
        "LangGraph uses StateGraph without human approval and does not support persistence."
    )
    established = agent._sentence_established_topics(negated_sentence)
    assert "StateGraph" in established
    assert "Human-in-the-loop" not in established
    assert "Persistence" not in established

    extracted = await extractor.extract(
        [
            {
                "title": "LangGraph Graph API",
                "url": "https://docs.langchain.com/oss/python/langgraph/graph-api",
                "content": multi_topic_sentence,
            }
        ],
        user_query=query,
    )
    assert len(extracted) == 1


@pytest.mark.anyio
async def test_r10_research_error_classification():
    # 1. Search failure
    agent = _make_agent()

    class FailingSearchService:
        async def search(self, query: str, max_results: int = 5):
            raise WebSearchError("Tavily API unreachable")

    agent.web_search_service = FailingSearchService()
    search_outcome = await agent.research("Explain LangGraph persistence.")
    assert search_outcome.status == ResearchStatus.SEARCH_FAILURE
    assert "search failed" in search_outcome.report.lower()
    assert agent.last_outcome is search_outcome

    # 2. Insufficient evidence (search succeeds with no results)
    class EmptySearchService:
        async def search(self, query: str, max_results: int = 5):
            return []

    agent.web_search_service = EmptySearchService()
    insufficient_outcome = await agent.research("Explain LangGraph persistence.")
    assert insufficient_outcome.status == ResearchStatus.INSUFFICIENT_EVIDENCE

    # 3. Extraction failure (official sources found, extractor fails)
    class OfficialSearchService:
        async def search(self, query: str, max_results: int = 5):
            return [
                {
                    "title": "LangGraph Overview",
                    "url": "https://docs.langchain.com/oss/python/langgraph/overview",
                    "content": "LangGraph uses StateGraph to coordinate stateful agent workflows.",
                }
            ]

    class BrokenExtractor(EvidenceExtractor):
        async def extract(self, search_results, user_query: str = ""):
            raise RuntimeError("Extractor parser failure")

    agent.web_search_service = OfficialSearchService()
    agent.evidence_extractor = BrokenExtractor()
    extraction_outcome = await agent.research("Explain LangGraph StateGraph.")
    assert extraction_outcome.status == ResearchStatus.EXTRACTION_FAILURE
    assert "extraction failed" in extraction_outcome.report.lower()

    # 4. Successful research
    agent.evidence_extractor = EvidenceExtractor()
    success_outcome = await agent.research("Explain LangGraph StateGraph.")
    assert success_outcome.status == ResearchStatus.SUCCESS
    assert "# LangGraph Research Report" in success_outcome.report
    assert success_outcome.evidence_count >= 1


@pytest.mark.anyio
async def test_r10_web_search_service_raises_when_all_tasks_fail():
    service = WebSearchService.__new__(WebSearchService)
    service.last_search_status = {}
    service._search_one = AsyncMock(side_effect=WebSearchError("Network timeout"))

    with pytest.raises(WebSearchError, match="Network timeout"):
        await service.search(
            query="Explain LangGraph persistence",
            max_results=5,
            frameworks=["LangGraph"],
        )

    assert service.last_search_status["failed_tasks"] > 0
    assert (
        service.last_search_status["failed_tasks"]
        == service.last_search_status["total_tasks"]
    )


@pytest.mark.anyio
async def test_r11_research_pipeline_uses_structured_logging_without_print(
    caplog, capsys
):
    backend_app = Path(__file__).resolve().parents[1] / "app"
    pipeline_files = [
        backend_app / "agents" / "research_agent.py",
        backend_app / "agents" / "research" / "evidence_extractor.py",
        backend_app / "services" / "web_search_service.py",
    ]

    for file_path in pipeline_files:
        tree = ast.parse(file_path.read_text(encoding="utf-8"))
        print_calls = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "print"
        ]
        assert not print_calls, (
            f"Found print() call(s) in {file_path.name} at lines {print_calls}"
        )

    agent = _make_agent()

    class StubSearchService:
        async def search(self, query: str, max_results: int = 5):
            return [
                {
                    "title": "LangGraph Overview",
                    "url": "https://docs.langchain.com/oss/python/langgraph/overview",
                    "content": (
                        "LangGraph uses a graph-based architecture to manage "
                        "stateful multi-agent workflows."
                    ),
                }
            ]

    agent.web_search_service = StubSearchService()

    with caplog.at_level(logging.INFO, logger="app"):
        outcome = await agent.research("Explain LangGraph architecture.")

    captured = capsys.readouterr()
    assert captured.out == ""
    assert outcome.status == ResearchStatus.SUCCESS

    events = [getattr(record, "event", None) for record in caplog.records]
    assert "research_started" in events
    assert "evidence_extraction_started" in events
    assert "evidence_extraction_completed" in events
    assert "research_completed" in events
