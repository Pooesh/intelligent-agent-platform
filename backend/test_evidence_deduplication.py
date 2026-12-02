
from app.agents.research.evidence_extractor import EvidenceExtractor


def test_duplicate_evidence_is_removed():

    extractor = EvidenceExtractor()

    supporting_sentence = (
        "LangGraph uses graph-based orchestration "
        "to manage stateful workflows."
    )

    search_results = [
        {
            "title": "LangGraph Overview",
            "url": (
                "https://docs.langchain.com/oss/python/"
                "langgraph/overview"
            ),
            "content": supporting_sentence,
        }
    ]

    evidence = [
        {
            "framework": "LangGraph",
            "feature": "Architecture",
            "description": supporting_sentence,
            "source_title": "LangGraph Overview",
            "source_url": (
                "https://docs.langchain.com/oss/python/"
                "langgraph/overview"
            ),
            "supporting_evidence": supporting_sentence,
        },
        {
            "framework": "LangGraph",
            "feature": "Architecture",
            "description": supporting_sentence,
            "source_title": "LangGraph Overview",
            "source_url": (
                "https://docs.langchain.com/oss/python/"
                "langgraph/overview"
            ),
            "supporting_evidence": supporting_sentence,
        },
    ]

    result = extractor.validate_evidence(
        evidence,
        search_results,
    )

    assert len(evidence) == 2
    assert len(result) == 1
    assert result[0]["framework"] == "LangGraph"
    assert result[0]["feature"] == "Architecture"
