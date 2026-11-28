# Copyright (c) Microsoft. All rights reserved.

"""
Sequential Workflow - Document review with human steering.

Extracted from: sequential_request_info.py

This workflow demonstrates a sequential pipeline where multiple agents
(drafter, editor, finalizer) work on a document in sequence, with
human-in-the-loop steering before the editor's review.

Flow:
1. Drafter creates initial document draft
2. Editor reviews and suggests improvements (with human steering)
3. Finalizer polishes and creates final version
4. Human approval before completing
"""

import logging
from typing import AsyncIterator, Optional

from agent_framework import (
    Message,
    WorkflowEvent,
    WorkflowRunState,
)
from agent_framework import AgentExecutorResponse
from agent_framework_orchestrations import AgentRequestInfoResponse, SequentialBuilder
from agent_framework_openai import OpenAIChatCompletionClient
from azure.identity import AzureCliCredential

from . import WorkflowConfig, format_review_conversation, model_agent_options, reply_text

logger = logging.getLogger(__name__)


async def run_sequential_workflow(
    config: WorkflowConfig,
    topic: str = "Write a brief introduction to artificial intelligence."
) -> AsyncIterator[WorkflowEvent]:
    """Run the sequential request workflow.
    
    Demonstrates sequential orchestration with human steering before
    the editor's review of a document.
    
    Args:
        config: WorkflowConfig with Azure OpenAI settings
        topic: Topic for the document
        
    Yields:
        WorkflowEvent objects for dashboard consumption
    """
    # Validate configuration
    config_error = config.validate()
    if config_error:
        yield WorkflowEvent(
            type="error",
            data={"message": config_error},
            source_executor_id="system"
        )
        return
    
    try:
        # Initialize chat client
        api_version = config.azure_openai_api_version
        
        if config.azure_openai_api_key:
            chat_client = OpenAIChatCompletionClient(
                model=config.azure_openai_chat_deployment,
                azure_endpoint=config.azure_openai_endpoint,
                api_version=api_version,
                api_key=config.azure_openai_api_key,
            )
        else:
            chat_client = OpenAIChatCompletionClient(
                model=config.azure_openai_chat_deployment,
                azure_endpoint=config.azure_openai_endpoint,
                api_version=api_version,
                credential=AzureCliCredential(),
            )
        
        logger.info("Starting sequential workflow")
        
        # Create agents for sequential document review
        drafter = chat_client.as_agent(
            name="drafter",
            default_options=model_agent_options(config),
            instructions="You are a document drafter. When given a topic, create a brief draft (2-3 sentences).",
        )
        
        editor = chat_client.as_agent(
            name="editor",
            default_options=model_agent_options(config),
            instructions=(
                "You are an editor. Review the draft and suggest improvements. "
                "Incorporate any human feedback that was provided."
            ),
        )
        
        finalizer = chat_client.as_agent(
            name="finalizer",
            default_options=model_agent_options(config),
            instructions=(
                "You are a finalizer. Take the edited content and create a polished final version. "
                "Incorporate any additional feedback provided."
            ),
        )
        
        # Build workflow with request info for editor only
        workflow = (
            SequentialBuilder(participants=[drafter, editor, finalizer])
            .with_request_info(agents=["editor"])
            .build()
        )
        
        yield WorkflowEvent(
            type="agent_message",
            data={"content": f"Starting document review: {topic}"},
            source_executor_id="system"
        )
        
        # Run workflow with human-in-the-loop
        pending_responses: Optional[dict[str, AgentRequestInfoResponse]] = None
        workflow_complete = False
        final_parts: list[str] = []
        
        while not workflow_complete:
            # Run or continue workflow
            stream = (
                workflow.run(responses=pending_responses, stream=True)
                if pending_responses
                else workflow.run(topic, stream=True)
            )
            
            pending_responses = None
            
            # Process events
            async for event in stream:
                if isinstance(event, WorkflowEvent) and event.type == "request_info":
                    if isinstance(event.data, AgentExecutorResponse):
                        # Display editor's response for human steering
                        agent_response = event.data.agent_response.text
                        yield WorkflowEvent(
                            type="agent_message",
                            data={
                                "agent": event.source_executor_id,
                                "content": agent_response
                            },
                            source_executor_id=event.source_executor_id
                        )
                        
                        # Request human input to steer the editor; the reply comes back from the yield
                        reply = yield WorkflowEvent(
                            type="input_required",
                            data={
                                "request_id": event.request_id,
                                "prompt": "Give feedback to have the editor revise, or leave blank to approve:",
                                "content": agent_response,
                                "email_context": (
                                    f"Document topic:\n{topic}\n\n"
                                    "Conversation so far:\n"
                                    f"{format_review_conversation(event.data.full_conversation)}"
                                ),
                                "agent": "editor"
                            },
                            source_executor_id="system"
                        )
                        
                        feedback = reply_text(reply)
                        if feedback:
                            yield WorkflowEvent(
                                type="agent_message",
                                data={"agent": "you", "content": feedback},
                                source_executor_id="you"
                            )
                        pending_responses = {
                            event.request_id: (
                                AgentRequestInfoResponse.from_strings([feedback])
                                if feedback
                                else AgentRequestInfoResponse.approve()
                            )
                        }
                
                elif isinstance(event, WorkflowEvent) and event.type == "output":
                    # Streaming emits the document in small chunks; collect them
                    if event.data:
                        final_parts.append(str(event.data))
                    workflow_complete = True
                
                elif isinstance(event, WorkflowEvent) and event.type == "status":
                    if event.state == WorkflowRunState.IDLE:
                        workflow_complete = True
        
        final_document = "".join(final_parts).strip()
        if final_document:
            yield WorkflowEvent(
                type="agent_message",
                data={"content": f"Final Document:\n{final_document}"},
                source_executor_id="system"
            )
        
        yield WorkflowEvent(
            type="workflow_complete",
            data={"status": "completed"},
            source_executor_id="system"
        )
    
    except Exception as e:
        logger.error(
            "Sequential workflow failed (exception_type=%s)",
            type(e).__name__,
        )
        yield WorkflowEvent(
            type="error",
            data={"message": "Workflow failed. Check server logs."},
            source_executor_id="system"
        )
