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

    for attempt in range(config.model_max_retries + 1):
        try:
            async with semaphore:
                return await asyncio.wait_for(
                    call(),
                    timeout=config.model_timeout_seconds,
                )
        except TimeoutError:
            raise
        except (ConnectionError, OSError) as exc:
            last_error = exc
            if attempt >= config.model_max_retries:
                break
            logger.warning(
                "Model call retry operation=%s attempt=%d",
                operation,
                attempt + 1,
            )
            await asyncio.sleep(0.05 * (attempt + 1))

    raise RuntimeError(
        f"Model call failed after retries (operation={operation})"
    ) from last_error


def model_agent_options(config: WorkflowConfig) -> dict[str, int]:
    """Return bounded output options for agent creation."""
    return {"max_tokens": config.model_max_tokens}


__all__ = [
    "WorkflowConfig",
    "bounded_model_call",
    "model_agent_options",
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
