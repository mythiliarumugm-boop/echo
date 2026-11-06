"""Cloud LLM brain using the OpenAI Chat Completions API with tool calling.

Skills from the registry are offered to the model as tools. When the model asks
for one, it is run through the ToolExecutor (so the safety policy applies) and
the result is fed back until the model produces a final spoken answer.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from echo.core.conversation import Conversation
from echo.core.executor import ToolExecutor
from echo.errors import BrainError
from echo.skills.base import Risk, SkillRegistry

log = logging.getLogger(__name__)


class OpenAIBrain:
    def __init__(
        self,
        executor: ToolExecutor,
        registry: SkillRegistry,
        model: str,
        system_prompt: str,
        client: Any | None = None,
        max_tool_rounds: int = 5,
    ) -> None:
        if client is None:
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise BrainError(
                    "The openai package is not installed. Run: pip install -e .[openai]"
                ) from exc
            client = OpenAI()  # reads OPENAI_API_KEY from the environment
        self.client = client
        self.executor = executor
        self.registry = registry
        self.model = model
        self.system_prompt = system_prompt
        self.max_tool_rounds = max_tool_rounds

    def tool_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": s.name,
                    "description": s.description,
                    "parameters": s.parameters,
                },
            }
            for s in self.registry
            if s.risk is not Risk.BLOCKED
        ]

    def respond(self, conversation: Conversation) -> str:
        messages: list[dict[str, Any]] = [{"role": "system", "content": self.system_prompt}]
        messages += [{"role": m.role, "content": m.content} for m in conversation.messages]

        tools = self.tool_definitions()
        extra: dict[str, Any] = {"tools": tools} if tools else {}

        for _ in range(self.max_tool_rounds):
            try:
                completion = self.client.chat.completions.create(
                    model=self.model, messages=messages, **extra
                )
            except Exception as exc:
                log.exception("LLM request failed")
                raise BrainError("I'm having trouble reaching my language model.") from exc

            message = completion.choices[0].message
            if not message.tool_calls:
                return (message.content or "").strip() or "I'm not sure what to say."

            messages.append(
                {
                    "role": "assistant",
                    "content": message.content,
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {
                                "name": call.function.name,
                                "arguments": call.function.arguments,
                            },
                        }
                        for call in message.tool_calls
                    ],
                }
            )
            for call in message.tool_calls:
                try:
                    args = json.loads(call.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = self.executor.execute(call.function.name, args)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

        return "Sorry, that request needed more steps than I'm allowed to take."
