# Copyright (c) Microsoft. All rights reserved.

"""
Workflows module - Extracted reusable workflow implementations.

This module contains extracted logic from the standalone HITL demo scripts,
refactored as async generators that yield WorkflowEvent objects for
integration with the main FastAPI dashboard.

Each workflow accepts a WorkflowConfig with shared Azure OpenAI and SMTP
credentials, and yields events for the dashboard to display and handle.
"""

import os
import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional, Sequence, TypeVar

from agent_framework import Message

logger = logging.getLogger(__name__)

T = TypeVar("T")
_CONCURRENCY_SEMAPHORES: dict[int, asyncio.Semaphore] = {}


@dataclass
class WorkflowConfig:
    """Shared configuration for all workflows.
    
    Contains Azure OpenAI credentials and SMTP settings needed by any workflow.
    """
    azure_openai_api_key: str
    azure_openai_endpoint: str
    azure_openai_chat_deployment: str
    azure_openai_api_version: str = "2024-12-01-preview"
    
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    
    email_recipient: str = ""

    model_max_retries: int = 2
    model_timeout_seconds: float = 60.0
    model_max_concurrent_calls: int = 4
    model_max_tokens: int = 2048

    @classmethod
    def from_env(cls) -> "WorkflowConfig":
        """Load configuration from environment variables."""
        return cls(
            azure_openai_api_key=os.getenv("AZURE_OPENAI_API_KEY", ""),
            azure_openai_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", ""),
            azure_openai_chat_deployment=(
                os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT_NAME")
                or os.getenv("AZURE_OPENAI_CHAT_MODEL")
                or ""
            ),
            azure_openai_api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
            smtp_host=os.getenv("SMTP_HOST", ""),
            smtp_port=int(os.getenv("SMTP_PORT", "465")),
            smtp_user=os.getenv("SMTP_USER", ""),
            # Google displays app passwords in groups separated by spaces; strip them.
            smtp_password=(
                os.getenv("SMTP_PASSWORD")
                or os.getenv("GMAIL_SMTP_APP_PASSWORD")
                or ""
            ).replace(" ", ""),
            email_recipient=os.getenv("EMAIL_RECIPIENT", ""),
            model_max_retries=_positive_int_env("MODEL_MAX_RETRIES", 2),
            model_timeout_seconds=_positive_float_env("MODEL_TIMEOUT_SECONDS", 60.0),
            model_max_concurrent_calls=_positive_int_env(
                "MODEL_MAX_CONCURRENT_CALLS", 4
            ),
            model_max_tokens=_positive_int_env("MODEL_MAX_TOKENS", 2048),
        )

    def validate(self) -> Optional[str]:
        """Validate required configuration.
        
        Returns:
            Error message if validation fails, None otherwise.
        """
        # API key is optional: workflows fall back to AzureCliCredential (az login).
        if not self.azure_openai_endpoint:
            return "Missing AZURE_OPENAI_ENDPOINT"
        if not self.azure_openai_chat_deployment:
            return "Missing AZURE_OPENAI_CHAT_DEPLOYMENT_NAME or AZURE_OPENAI_CHAT_MODEL"
        return None


def _positive_int_env(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
        return value if value > 0 else default
    except ValueError:
        return default


def _positive_float_env(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
        return value if value > 0 else default
    except ValueError:
        return default


def _concurrency_semaphore(limit: int) -> asyncio.Semaphore:
    semaphore = _CONCURRENCY_SEMAPHORES.get(limit)
    if semaphore is None:
        semaphore = asyncio.Semaphore(limit)
        _CONCURRENCY_SEMAPHORES[limit] = semaphore
    return semaphore


async def bounded_model_call(
    config: WorkflowConfig,
    operation: str,
    call: Callable[[], Awaitable[T]],
) -> T:
    """Apply timeout, retry, and concurrency limits to one model operation."""
    last_error: BaseException | None = None
    semaphore = _concurrency_semaphore(config.model_max_concurrent_calls)
    started = time.monotonic()

    for attempt in range(config.model_max_retries + 1):
        try:
            async with semaphore:
                result = await asyncio.wait_for(
                    call(),
                    timeout=config.model_timeout_seconds,
                )
            duration_ms = int((time.monotonic() - started) * 1000)
            logger.info(
                "Model call outcome=success operation=%s duration_ms=%d",
                operation,
                duration_ms,
            )
            return result
        except TimeoutError:
            duration_ms = int((time.monotonic() - started) * 1000)
            logger.warning(
                "Model call outcome=timeout operation=%s duration_ms=%d",
                operation,
                duration_ms,
            )
            raise
        except (ConnectionError, OSError) as exc:
            last_error = exc
            if attempt >= config.model_max_retries:
                break
            logger.warning(
                "Model call outcome=retry operation=%s attempt=%d",
                operation,
                attempt + 1,
            )
            await asyncio.sleep(0.05 * (attempt + 1))
        except Exception as exc:
            duration_ms = int((time.monotonic() - started) * 1000)
            logger.error(
                "Model call outcome=failure operation=%s duration_ms=%d "
                "exception_type=%s",
                operation,
                duration_ms,
                type(exc).__name__,
            )
            raise

    duration_ms = int((time.monotonic() - started) * 1000)
    logger.error(
        "Model call outcome=failure operation=%s duration_ms=%d",
        operation,
        duration_ms,
    )
    raise RuntimeError(
        f"Model call failed after retries (operation={operation})"
    ) from last_error


def validate_model_text(value: object, operation: str) -> str:
    """Require bounded, non-empty text from a model response."""
    if not isinstance(value, str):
        raise ValueError(f"Model returned invalid text for {operation}")
    text = value.strip()
    if not text:
        raise ValueError("Model returned empty text")
    if len(text) > 20_000:
        raise ValueError(f"Model output exceeds 20,000 characters for {operation}")
    return text


def extract_agent_text(response: object, operation: str) -> str:
    """Extract and validate text from AgentResponse or dictionary responses."""
    if isinstance(response, dict):
        value = response.get("content")
    else:
        value = getattr(response, "text", None)
    return validate_model_text(value, operation)


def validate_magentic_plan(value: object) -> str:
    """Validate the minimum structure for a Magentic manager plan."""
    text = validate_model_text(value, "Magentic plan")
    if "PLAN:" not in text.upper():
        raise ValueError("Magentic plan must contain PLAN:")
    upper_text = text.upper()
    if not all(f"STEP {step}" in upper_text for step in range(1, 4)):
        raise ValueError("Magentic plan must contain Step 1, Step 2, and Step 3")
    return text


def model_agent_options(config: WorkflowConfig) -> dict[str, int]:
    """Return bounded output options for agent creation."""
    return {"max_tokens": config.model_max_tokens}


__all__ = [
    "WorkflowConfig",
    "bounded_model_call",
    "model_agent_options",
    "validate_magentic_plan",
    "validate_model_text",
    "extract_agent_text",
    "reply_approved",
    "reply_text",
]


# Human-in-the-loop protocol: a workflow generator yields an ``approval_required`` or
# ``input_required`` event and receives the human's reply as the result of the ``yield``
# (via ``agen.asend(reply)``). Plain ``async for`` consumers send ``None``.

def reply_approved(reply: Optional[dict], default: bool = False) -> bool:
    """Return whether the human approved. ``default`` applies when no human replied."""
    if reply is None:
        return default
    return bool(reply.get("approved", False))


def reply_text(reply: Optional[dict]) -> str:
    """Return the text the human entered, or an empty string."""
    if reply is None:
        return ""
    return str(reply.get("input") or reply.get("feedback") or "").strip()


def format_review_conversation(messages: Sequence[Message]) -> str:
    """Format user and agent conversation messages for human review."""
    sections = []
    for message in messages:
        role = message.role
        if role not in ("user", "assistant") or not message.text:
            continue
        name = message.author_name or ("User" if role == "user" else "Assistant")
        sections.append(f"{name}:\n{message.text}")
    return "\n\n".join(sections)
