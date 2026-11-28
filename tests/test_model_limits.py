"""Tests for shared model-call guardrails."""

import asyncio

import pytest

from workflows import WorkflowConfig, bounded_model_call, model_agent_options


@pytest.fixture
def configured() -> WorkflowConfig:
    return WorkflowConfig(
        azure_openai_api_key="test-key",
        azure_openai_endpoint="https://example.invalid",
        azure_openai_chat_deployment="test",
        model_max_retries=2,
        model_timeout_seconds=0.1,
        model_max_concurrent_calls=1,
        model_max_tokens=512,
    )


def test_bounded_model_call_times_out(configured: WorkflowConfig) -> None:
    configured.model_timeout_seconds = 0.01
    async def never_finishes() -> str:
        await asyncio.sleep(1)
        return "late"

    with pytest.raises(TimeoutError):
        asyncio.run(bounded_model_call(configured, "test-call", never_finishes))


def test_bounded_model_call_retries_and_succeeds(
    configured: WorkflowConfig,
) -> None:
    attempts = 0

    async def recoverable_call() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ConnectionError("temporary")
        return "ok"

    result = asyncio.run(
        bounded_model_call(configured, "test-call", recoverable_call)
    )

    assert result == "ok"
    assert attempts == 3


def test_bounded_model_call_limits_concurrency(
    configured: WorkflowConfig,
) -> None:
    active = 0
    peak = 0

    async def tracked_call() -> str:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.02)
        active -= 1
        return "ok"

    async def run_all() -> list[str]:
        return await asyncio.gather(
            bounded_model_call(configured, "one", tracked_call),
            bounded_model_call(configured, "two", tracked_call),
            bounded_model_call(configured, "three", tracked_call),
        )

    assert asyncio.run(run_all()) == ["ok", "ok", "ok"]
    assert peak == 1


def test_model_agent_options_bound_output_tokens(
    configured: WorkflowConfig,
) -> None:
    assert model_agent_options(configured) == {"max_tokens": 512}
