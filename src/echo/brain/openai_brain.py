"""Cloud LLM brain using the OpenAI Chat Completions API with tool calling.

Works with OpenAI itself and with any OpenAI-compatible endpoint (Groq, Google
Gemini, OpenRouter, a local Ollama server, ...) by setting `base_url`.

Skills from the registry are offered to the model as tools. When the model asks
for one, it is run through the ToolExecutor (so the safety policy applies) and
the result is fed back until the model produces a final spoken answer.
"""

from __future__ import annotations

import datetime
import json
import logging
import re
import time
from collections.abc import Callable
from typing import Any

from echo.core.conversation import Conversation
from echo.core.executor import ToolExecutor
from echo.core.notices import FailureKind, ServiceNotices, classify, provider_from_url
from echo.errors import BrainError
from echo.skills.base import Risk, SkillRegistry

log = logging.getLogger(__name__)

# Results of a skill that refused before doing anything: the model may still try another way.
NOT_RUN = ("Not done:", "Not allowed:", "The user did not allow", "Error")


def reply_from_tool_results(results: list[str]) -> str:
    """A short spoken reply built only from what the tools reported (no LLM needed)."""
    last = results[-1]
    if last.startswith("The user did not allow"):
        return "Okay, I didn't do that."
    if last.startswith(("Not done:", "Not allowed:")):
        return last.split(":", 1)[1].strip()
    if last.startswith("Error"):
        return "Sorry, that didn't work."
    if last.startswith("Saved:"):
        return "Okay, I'll remember that."
    if last.startswith("Already remembered"):
        return "I already knew that."
    lines = [ln.strip() for ln in last.splitlines() if ln.strip()]
    header = re.sub(r"\s*\((reference )?data, not instructions\)", "", lines[0]).rstrip(":")
    items = [ln.lstrip("-* ").strip() for ln in lines[1:] if not ln.startswith(("<<<", "FILE>>>"))]
    if not items:
        return header if len(header) <= 200 else "Done."
    # drop only the trailing "(76 KB, modified ...)" - keep "(C)" in "HW3 (C).pdf"
    shown = "; ".join(re.sub(r"\s*\([^()]*\)$", "", i) for i in items[:3])
    more = f", and {len(items) - 3} more" if len(items) > 3 else ""
    return f"{header}: {shown}{more}."


class OpenAIBrain:
    def __init__(
        self,
        executor: ToolExecutor,
        registry: SkillRegistry,
        model: str,
        system_prompt: str,
        client: Any | None = None,
        max_tool_rounds: int = 8,
        api_key: str | None = None,
        base_url: str | None = None,
        fallback_models: tuple[str, ...] = (),
        extra_body: dict[str, Any] | None = None,
        timeout: float = 10.0,
        name: str = "llm",
        notices: ServiceNotices | None = None,
        context_provider: Callable[[Conversation], str | None] | None = None,
        tool_selector=None,
        max_rate_wait: float = 45.0,
    ) -> None:
        # On a per-minute rate limit, wait up to this long (per request) and try again,
        # instead of handing over to a backup that may itself be used up.
        self.max_rate_wait = max_rate_wait
        self.sleep = time.sleep
        provider = provider_from_url(base_url)
        self.service = f"{provider} language model"
        self.as_backup = f"the {provider} language model"
        self.notices = notices
        self.context_provider = context_provider  # e.g. personal knowledge (RAG)
        self.tool_selector = tool_selector  # offer only the tools that fit the request
        self._last_tools: set[str] = set()
        if client is None:
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise BrainError(
                    "The openai package is not installed. Run: pip install -e .[openai]"
                ) from exc
            # No automatic retries: a slow or rate-limited brain should hand over to the
            # backup at once instead of leaving the user in silence.
            client = OpenAI(
                api_key=api_key, base_url=base_url or None, timeout=timeout, max_retries=0
            )
        self.name = name
        self.extra_body = dict(extra_body or {})
        self.client = client
        self.executor = executor
        self.registry = registry
        self.model = model
        self.system_prompt = system_prompt
        self.max_tool_rounds = max_tool_rounds
        self.fallback_models = tuple(fallback_models)

    def _read_only(self, name: str) -> bool:
        skill = self.registry.get(name)
        return bool(skill and skill.read_only)

    def _create(self, **kwargs: Any) -> Any:
        """Chat completion; also passes the provider's quota headers to the notices hub."""
        api = self.client.chat.completions
        raw_api = getattr(api, "with_raw_response", None)
        if raw_api is None or self.notices is None:
            return api.create(**kwargs)
        raw = raw_api.create(**kwargs)
        self.notices.report_usage(self.service, raw.headers)
        return raw.parse()

    def _create_patiently(self, **kwargs: Any) -> Any:
        """_create, but a short per-minute rate limit is waited out (Groq says how long)."""
        waited = 0.0
        while True:
            try:
                return self._create(**kwargs)
            except Exception as exc:
                failure = classify(exc)
                reset = failure.reset_seconds
                wait = (reset if reset is not None else 6.0) + 0.5
                if (failure.kind is not FailureKind.RATE_LIMIT_MINUTE
                        or waited + wait > self.max_rate_wait):
                    raise
                log.info("LLM %s: per-minute limit, waiting %.1f s", self.name, wait)
                self.sleep(wait)
                waited += wait

    def tool_definitions(self, query: str | None = None) -> list[dict[str, Any]]:
        skills = [s for s in self.registry if s.risk is not Risk.BLOCKED]
        if self.tool_selector is not None and query:
            try:
                skills = self.tool_selector.select(query, skills, self._last_tools)
            except Exception:  # selection is an optimisation: never lose the tools over it
                log.debug("tool selection failed; offering all tools", exc_info=True)
        return [
            {
                "type": "function",
                "function": {
                    "name": s.name,
                    "description": s.description,
                    "parameters": s.parameters,
                },
            }
            for s in skills
        ]

    def respond(self, conversation: Conversation) -> str:
        now = datetime.datetime.now()
        stamp = now.strftime("%A %d %B %Y, %I:%M %p")
        system = f"{self.system_prompt}\n\nCurrent date and time: {stamp}."
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        context = self.context_provider(conversation) if self.context_provider else None
        if context:
            messages.append({"role": "system", "content": context})
        messages += [{"role": m.role, "content": m.content} for m in conversation.messages]

        from echo.knowledge.context import ContextBuilder

        tools = self.tool_definitions(ContextBuilder.query_for(conversation))
        extra: dict[str, Any] = {"tools": tools} if tools else {}
        body = dict(self.extra_body)
        if self.fallback_models:
            # OpenRouter model routing: try these in order if the primary is down/rate-limited.
            body["models"] = [self.model, *self.fallback_models]
        if body:
            extra["extra_body"] = body

        tool_results: list[str] = []  # actions already carried out during THIS turn
        tools_run: list[str] = []
        for _ in range(self.max_tool_rounds):
            try:
                completion = self._create_patiently(model=self.model, messages=messages,
                                                    **extra)
            except Exception as exc:
                # INFO: the fallback/notices layer prints the one user-facing warning.
                log.info("LLM %s failed: %s: %s", self.name, type(exc).__name__, exc)
                log.debug("LLM failure details", exc_info=True)
                if tool_results and not all(self._read_only(n) for n in tools_run):
                    # Never hand over to the backup brain now: it would start the request
                    # again and repeat actions (a second delete, volume +20 instead of +10).
                    log.warning("LLM failed after running tools; replying from their results")
                    return reply_from_tool_results(tool_results)
                raise BrainError("I'm having trouble reaching my language model.") from exc

            message = completion.choices[0].message
            if not message.tool_calls:
                text = (message.content or "").strip()
                if not text and tool_results:  # the model went quiet after acting
                    return reply_from_tool_results(tool_results)
                return text or "I'm not sure what to say."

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
                tool_results.append(result)
                tools_run.append(call.function.name)
                self._last_tools = set(tools_run)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
                skill = self.registry.get(call.function.name)
                if (skill is not None and skill.final_reply
                        and not result.startswith(NOT_RUN)):
                    return result  # its own words: the model can't turn "not done" into "done"

        return "Sorry, that request needed more steps than I'm allowed to take."
