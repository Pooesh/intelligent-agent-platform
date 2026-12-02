
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.api.v1.endpoints.agents import agent_chat
from app.observability.execution_tracker import ExecutionTracker


# ---------------------------------------------------------
# ExecutionTracker unit tests
# ---------------------------------------------------------

def test_successful_execution_records_selected_agent():
    tracker = ExecutionTracker("Explain Java Stream API")

    record = tracker.complete("coding")

    assert record["selected_agent"] == "coding"
    assert record["execution_status"] == "success"
    assert record["error"] is None
    assert record["execution_time_ms"] >= 0


def test_failed_execution_preserves_selected_agent_and_error():
    tracker = ExecutionTracker("Generate Java code")
    tracker.set_selected_agent("coding")

    error = ValueError("Java compilation failed")
    record = tracker.fail(error)

    assert record["selected_agent"] == "coding"
    assert record["execution_status"] == "failure"
    assert record["error"] == "ValueError: Java compilation failed"
    assert record["execution_time_ms"] >= 0


def test_failure_before_agent_selection_keeps_agent_empty():
    tracker = ExecutionTracker("Test supervisor failure")

    record = tracker.fail(RuntimeError("Supervisor failed"))

    assert record["selected_agent"] == ""
    assert record["execution_status"] == "failure"
    assert record["error"] == "RuntimeError: Supervisor failed"


def test_empty_exception_message_has_fallback_description():
    tracker = ExecutionTracker("Test empty exception")

    record = tracker.fail(NotImplementedError())

    assert record["execution_status"] == "failure"
    assert record["error"] == (
        "NotImplementedError: No error message provided."
    )


# ---------------------------------------------------------
# Agent API endpoint tests
# ---------------------------------------------------------

@pytest.mark.asyncio
async def test_agent_chat_success_saves_execution():
    request = MagicMock()
    request.user_query = "Explain Java Stream API"

    graph_result = {
        "selected_agent": "coding",
        "agent_response": "Java Stream API explanation",
    }

    with patch(
        "app.api.v1.endpoints.agents.agent_graph.ainvoke",
        new_callable=AsyncMock,
        return_value=graph_result,
    ) as mock_ainvoke, patch(
        "app.api.v1.endpoints.agents.ExecutionRepository"
    ) as mock_repository:

        repository = mock_repository.return_value
        repository.save_execution = AsyncMock()

        response = await agent_chat(request)

        mock_ainvoke.assert_awaited_once()

        graph_config = mock_ainvoke.await_args.kwargs["config"]
        assert "execution_tracker" in graph_config["configurable"]

        repository.save_execution.assert_awaited_once()

        saved_record = repository.save_execution.await_args.args[0]

        assert saved_record["selected_agent"] == "coding"
        assert saved_record["execution_status"] == "success"
        assert saved_record["error"] is None

        assert response.selected_agent == "coding"
        assert response.agent_response == "Java Stream API explanation"


@pytest.mark.asyncio
async def test_agent_chat_failure_saves_execution():
    request = MagicMock()
    request.user_query = "Generate Java code"

    with patch(
        "app.api.v1.endpoints.agents.agent_graph.ainvoke",
        new_callable=AsyncMock,
        side_effect=RuntimeError("Agent processing failed"),
    ), patch(
        "app.api.v1.endpoints.agents.ExecutionRepository"
    ) as mock_repository:

        repository = mock_repository.return_value
        repository.save_execution = AsyncMock()

        with pytest.raises(HTTPException) as exc_info:
            await agent_chat(request)

        assert exc_info.value.status_code == 502

        repository.save_execution.assert_awaited_once()

        saved_record = repository.save_execution.await_args.args[0]

        assert saved_record["execution_status"] == "failure"
        assert saved_record["selected_agent"] == ""
        assert saved_record["error"] == (
            "RuntimeError: Agent processing failed"
        )


@pytest.mark.asyncio
async def test_agent_chat_failure_after_selection_preserves_agent():
    request = MagicMock()
    request.user_query = "Generate Java code"

    async def simulate_graph_failure(graph_input, config):
        tracker = config["configurable"]["execution_tracker"]
        tracker.set_selected_agent("coding")
        raise RuntimeError("Java compilation failed")

    with patch(
        "app.api.v1.endpoints.agents.agent_graph.ainvoke",
        new_callable=AsyncMock,
        side_effect=simulate_graph_failure,
    ), patch(
        "app.api.v1.endpoints.agents.ExecutionRepository"
    ) as mock_repository:

        repository = mock_repository.return_value
        repository.save_execution = AsyncMock()

        with pytest.raises(HTTPException) as exc_info:
            await agent_chat(request)

        assert exc_info.value.status_code == 502

        repository.save_execution.assert_awaited_once()

        saved_record = repository.save_execution.await_args.args[0]

        assert saved_record["selected_agent"] == "coding"
        assert saved_record["execution_status"] == "failure"
        assert saved_record["error"] == (
            "RuntimeError: Java compilation failed"
        )
