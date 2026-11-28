"""Deterministic tests for model-output validation and telemetry."""

import asyncio
import logging

import pytest

from workflows import (
    WorkflowConfig,
    bounded_model_call,
    extract_agent_text,
    validate_magentic_plan,
    validate_model_text,
)


@pytest.fixture
def configured() -> WorkflowConfig:
    return WorkflowConfig(
        azure_openai_api_key="test-key",
        azure_openai_endpoint="https://example.invalid",
        azure_openai_chat_deployment="test",
        model_max_retries=1,
        model_timeout_seconds=0.1,
    )


@pytest.mark.parametrize("value", ["", "   ", "\n"])
def test_validate_model_text_rejects_empty_output(value: str) -> None:
    with pytest.raises(ValueError, match="Model returned empty text"):
        validate_model_text(value, "draft")


def test_validate_model_text_rejects_oversized_output() -> None:
    with pytest.raises(ValueError, match="Model output exceeds"):
        validate_model_text("x" * 20_001, "draft")


def test_validate_magentic_plan_requires_steps() -> None:
    with pytest.raises(ValueError, match="Magentic plan must contain PLAN"):
        validate_magentic_plan("Research and synthesize")

    plan = validate_magentic_plan(
        "PLAN: Step 1: Research. Step 2: Evaluate. Step 3: Synthesize."
    )
    assert plan.startswith("PLAN:")


def test_extract_agent_text_supports_agent_response_and_dict() -> None:
    class AgentResponse:
        text = "Response from text property"

    assert extract_agent_text(AgentResponse(), "handoff") == "Response from text property"
    assert extract_agent_text({"content": "Dictionary response"}, "handoff") == "Dictionary response"


def test_bounded_model_call_logs_sanitized_success(
    configured: WorkflowConfig,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def succeeds() -> str:
        return "provider output must not be logged"

    with caplog.at_level(logging.INFO, logger="workflows"):
        result = asyncio.run(
            bounded_model_call(configured, "validation-test", succeeds)
        )

    assert result == "provider output must not be logged"
    assert "validation-test" in caplog.text
    assert "outcome=success" in caplog.text
    assert "provider output must not be logged" not in caplog.text


def test_bounded_model_call_logs_sanitized_timeout(
    configured: WorkflowConfig,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def never_finishes() -> str:
        await asyncio.sleep(1)
        return "secret late output"

    configured.model_timeout_seconds = 0.01
    with caplog.at_level(logging.WARNING, logger="workflows"):
        with pytest.raises(TimeoutError):
            asyncio.run(
                bounded_model_call(configured, "timeout-test", never_finishes)
            )

    assert "timeout-test" in caplog.text
    assert "outcome=timeout" in caplog.text
    assert "secret late output" not in caplog.text
