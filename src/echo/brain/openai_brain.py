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


# What a reply may claim, and the tool that must have succeeded for the claim to be true.
CLAIMS: tuple[tuple[str, str], ...] = (
    (r"\bmoved\b", "move_files"),
    (r"\b(?:deleted|removed|recycle bin)\b", "delete_files"),
    (r"\brenamed\b", "rename_file"),
    (r"\b(?:created|made)\b.{0,40}\bfolder\b", "create_folder"),
    (r"\b(?:noted|saved (?:that|it|a note)|added (?:that|it) to your notes)\b", "take_note"),
    (r"\b(?:sent|emailed)\b", "send_email"),
    (r"\b(?:added|put|scheduled)\b.{0,40}\b(?:calendar|event)\b", "add_calendar_event"),
    (r"\b(?:added|scheduled|planned|booked|set up)\b.{0,40}\bstudy sessions?\b",
     "plan_study_sessions"),
)
NEGATED = re.compile(r"(?i)\b(?:not|no|never|haven't|hasn't|didn't|couldn't|can't|cannot|"
                     r"wasn't|won't|unable)\b|n't\b")


FILE_TOOLS = ("find_files", "list_folder", "create_folder", "move_files", "rename_file",
              "delete_files")
FILE_REQUEST = re.compile(r"(?i)\b(?:move|copy|rename|delete|create|make|put|organi[sz]e)\b"
                          r".{0,80}\b(?:files?|folders?|pdfs?|documents?|downloads)\b")


def bad_tool_call(exc: BaseException) -> bool:
    """The provider rejected the model's tool call (a tool not offered, or broken JSON)."""
    text = str(exc).lower()
    return ("not in request.tools" in text or "tool call validation failed" in text
            or "failed to parse tool call arguments" in text)


def claimed_but_not_done(text: str, tools_run: list[str], results: list[str]) -> list[str]:
    """Tools the reply says were used ("I've moved the PDFs") that didn't succeed in this
    turn. Replies that say something was NOT done are left alone."""
    if not text or NEGATED.search(text):
        return []
    done = {name for name, result in zip(tools_run, results, strict=False)
            if not result.startswith(NOT_RUN)}
    lowered = text.lower()
    return [tool for pattern, tool in CLAIMS
            if re.search(pattern, lowered) and tool not in done]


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
                recent = set(self._last_tools)
                if FILE_REQUEST.search(query):  # "make a folder and move the PDFs": all of them
                    recent |= set(FILE_TOOLS)
                skills = self.tool_selector.select(query, skills, recent)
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
        checked_claims = nudged_after_refusal = False
        tool_retries = 0
        for _ in range(self.max_tool_rounds):
            try:
                completion = self._create_patiently(model=self.model, messages=messages,
                                                    **extra)
            except Exception as exc:
                # INFO: the fallback/notices layer prints the one user-facing warning.
                log.info("LLM %s failed: %s: %s", self.name, type(exc).__name__, exc)
                log.debug("LLM failure details", exc_info=True)
                if bad_tool_call(exc) and tool_retries < 2:
                    # It called a tool it wasn't offered, or wrote broken arguments: say
                    # which tools it has and let it try again.
                    tool_retries += 1
                    names = ", ".join(t["function"]["name"] for t in extra.get("tools", []))
                    messages.append({"role": "user", "content": (
                        "(Check from Echo, not the user: that tool call was invalid. Use only "
                        f"these tools, with valid JSON arguments: {names}. For files and "
                        "folders use the file tools, never the screen.)")})
                    continue
                if tool_results and not all(self._read_only(n) for n in tools_run):
                    # Never hand over to the backup brain now: it would start the request
                    # again and repeat actions (a second delete, volume +20 instead of +10).
                    log.warning("LLM failed after running tools; replying from their results")
                    return reply_from_tool_results(tool_results)
                raise BrainError("I'm having trouble reaching my language model.") from exc

            message = completion.choices[0].message
            if not message.tool_calls:
                text = (message.content or "").strip()
                if (not text and tool_results and tool_results[-1].startswith("Not done:")
                        and not nudged_after_refusal):
                    # A tool said "not done, use X instead" and the model went quiet: ask
                    # once more, instead of reading the refusal out as the answer.
                    nudged_after_refusal = True
                    messages.append({"role": "user", "content": (
                        "(Check from Echo, not the user: the last tool said it was not done. "
                        "Follow its advice and finish the request with the right tools, or "
                        "tell the user plainly what isn't done.)")})
                    continue
                if not text and tool_results:  # the model went quiet after acting
                    return reply_from_tool_results(tool_results)
                missing = claimed_but_not_done(text, tools_run, tool_results)
                if missing and not checked_claims:
                    # "I've moved the PDFs" without move_files: send it back once.
                    checked_claims = True
                    log.warning("reply claims %s but it didn't run; asking again", missing)
                    messages.append({"role": "assistant", "content": text})
                    messages.append({"role": "user", "content": (
                        f"(Check from Echo, not the user: your reply says it's done, but "
                        f"{', '.join(missing)} did not run successfully in this turn. If it "
                        f"still needs doing, call {missing[0]} now. Otherwise tell the user "
                        "plainly that it is NOT done.)")})
                    continue
                if missing:
                    return ("Sorry, I said that was done, but it isn't: "
                            f"{', '.join(m.replace('_', ' ') for m in missing)} didn't run.")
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
                if result.startswith("The user did not allow"):
                    # The user said no: never let the model improvise ("I've scheduled...")
                    # or try another way to do what was refused.
                    return "Okay, I won't do that."
                skill = self.registry.get(call.function.name)
                if (skill is not None and skill.final_reply
                        and not result.startswith(NOT_RUN)):
                    return result  # its own words: the model can't turn "not done" into "done"
                if result.startswith("Not done: that's file work") and "tools" in extra:
                    # The screen agent sent file work back: stop offering it this turn and
                    # make sure every file tool is offered, so the model takes the advice.
                    everything = {t["function"]["name"]: t for t in self.tool_definitions()}
                    names = [t["function"]["name"] for t in extra["tools"]
                             if t["function"]["name"] != call.function.name]
                    names += [n for n in FILE_TOOLS if n in everything and n not in names]
                    extra["tools"] = [everything[n] for n in names if n in everything]

        return "Sorry, that request needed more steps than I'm allowed to take."
