
import pytest

from app.agents.research.evidence_extractor import EvidenceExtractor


@pytest.mark.anyio
async def test_evidence_extraction():
    extractor = EvidenceExtractor()

    search_results = [
        {
            "title": "LangGraph Overview",
            "url": "https://docs.langchain.com/oss/python/langgraph/overview",
            "content": (
                "LangGraph uses graph-based orchestration to manage "
                "stateful workflows. "
                "LangGraph supports checkpointing to persist graph state "
                "and resume execution."
            ),
        },
        {
            "title": "CrewAI Introduction",
            "url": "https://docs.crewai.com/",
            "content": (
                "CrewAI provides role-based agents that collaborate "
                "to complete assigned tasks. "
                "CrewAI supports multiple agents working together "
                "through coordinated task execution."
            ),
        },
    ]

    evidence = await extractor.extract(
        search_results,
        user_query="Compare framework architectures and features",
    )

    assert isinstance(evidence, list)
    assert evidence, "Expected evidence from the official documentation."

    frameworks = {item["framework"] for item in evidence}

    assert frameworks.issubset({"LangGraph", "CrewAI"})

    for item in evidence:
        assert item["framework"] in {"LangGraph", "CrewAI"}
        assert item["feature"]
        assert item["description"]
        assert item["source_title"]
        assert item["source_url"]
        assert item["supporting_evidence"]

        assert (
            item["verification_status"]
            == "Exact source wording validated"
        )

        # Evidence must preserve exact wording from its source.
        source = next(
            result
            for result in search_results
            if result["url"] == item["source_url"]
        )

        normalized_source = extractor._canonicalize_for_match(
            source["content"]
        )
        normalized_evidence = extractor._canonicalize_for_match(
            item["supporting_evidence"]
        )

        assert normalized_evidence in normalized_source


@pytest.mark.anyio
async def test_evidence_extraction_with_empty_results():
    extractor = EvidenceExtractor()

    evidence = await extractor.extract([])

    assert evidence == []


@pytest.mark.anyio
async def test_evidence_extraction_rejects_unsupported_sources():
    extractor = EvidenceExtractor()

    search_results = [
        {
            "title": "Unofficial LangGraph Article",
            "url": "https://example.com/langgraph",
            "content": (
                "LangGraph uses graph-based orchestration to manage "
                "stateful workflows."
            ),
        }
    ]

    evidence = await extractor.extract(search_results)

    assert evidence == []
