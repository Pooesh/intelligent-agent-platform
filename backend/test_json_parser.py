
import pytest

from app.agents.research.evidence_extractor import EvidenceExtractor


def test_extract_framework_identifies_langgraph():
    result = {
        "url": "https://docs.langchain.com/oss/python/langgraph/overview"
    }

    assert EvidenceExtractor._get_framework(result) == "LangGraph"


def test_extract_framework_identifies_crewai():
    result = {
        "url": "https://docs.crewai.com/"
    }

    assert EvidenceExtractor._get_framework(result) == "CrewAI"


def test_extract_framework_identifies_autogen():
    result = {
        "url": "https://microsoft.github.io/autogen/"
    }

    assert EvidenceExtractor._get_framework(result) == "AutoGen"


def test_extract_framework_rejects_unknown_source():
    result = {
        "url": "https://example.com/documentation"
    }

    assert EvidenceExtractor._get_framework(result) is None


def test_markdown_noise_is_removed():
    content = """
    # LangGraph Overview

    LangGraph uses graph-based orchestration to manage stateful workflows.

    ```python
    print("This should be removed")
    ```

    CrewAI provides role-based agents that collaborate on assigned tasks.
    """

    cleaned = EvidenceExtractor._remove_markdown_noise(content)

    assert "LangGraph uses graph-based orchestration" in cleaned
    assert "CrewAI provides role-based agents" in cleaned
    assert "print(" not in cleaned


def test_sentence_feature_inference():
    sentence = (
        "LangGraph supports checkpointing to persist graph state "
        "and resume execution."
    )

    feature = EvidenceExtractor._infer_feature(sentence)

    assert feature == "State management"


def test_exact_duplicate_detection():
    sentence = (
        "LangGraph uses graph-based orchestration to manage stateful workflows."
    )

    assert EvidenceExtractor._is_near_duplicate(
        sentence,
        [sentence],
    )


def test_distinct_evidence_is_not_duplicate():
    first = (
        "LangGraph supports checkpointing to persist graph state "
        "and resume execution."
    )

    second = (
        "CrewAI provides role-based agents that collaborate "
        "to complete assigned tasks."
    )

    assert not EvidenceExtractor._is_near_duplicate(
        second,
        [first],
    )


@pytest.mark.parametrize(
    "invalid_input",
    [None, "", "not a list", {}],
)
def test_extract_rejects_invalid_search_results(invalid_input):
    extractor = EvidenceExtractor()

    import asyncio

    result = asyncio.run(extractor.extract(invalid_input))

    assert result == []
