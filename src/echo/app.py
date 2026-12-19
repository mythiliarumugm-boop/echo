"""Composition root: build a ready-to-run Assistant from Settings.

This is the only module that knows which concrete provider classes exist.
Provider imports are lazy, so optional dependencies (openai, audio libraries)
are only needed when that provider is actually selected.
"""

from __future__ import annotations

import dataclasses
import logging
import os
import threading
from pathlib import Path

from echo.brain.base import Brain
from echo.brain.fallback import FallbackBrain
from echo.brain.rules import RuleBasedBrain
from echo.channels.base import InputChannel, OutputChannel
from echo.config import PROJECT_ROOT, Settings, resolve_path
from echo.core.conversation import Conversation
from echo.core.executor import ToolExecutor
from echo.core.notices import FailureKind, ServiceNotices, classify
from echo.core.orchestrator import Assistant, greeting
from echo.core.safety import PermissionPolicy
from echo.errors import ConfigError
from echo.skills.base import SkillRegistry
from echo.skills.builtin import register_builtin_skills
from echo.speech.stt.base import SpeechToText

log = logging.getLogger(__name__)


def build_channels(
    settings: Settings,
    text_mode: bool,
    notices: ServiceNotices | None = None,
    vocabulary=None,
    control=None,
) -> tuple[InputChannel, OutputChannel]:
    name = settings.assistant.name
    if text_mode:
        from echo.channels.console import ConsoleInput, ConsoleOutput

        return ConsoleInput(), ConsoleOutput(name)

    from echo.channels.voice import VoiceInput, VoiceOutput

    stt = build_stt(settings, notices, vocabulary)
    recorder = build_recorder(settings)

    tts = build_tts(settings)
    listen = settings.listen
    ears = VoiceInput(recorder, stt, settings.audio.continuation_wait,
                      settings.audio.max_continuations, mode=listen.mode,
                      wake_words=listen.wake_words, follow_up_seconds=listen.follow_up_seconds,
                      wake_listener=build_wake_listener(settings),
                      start_asleep=listen.start_asleep, idle_seconds=listen.idle_minutes * 60,
                      greeting=lambda: f"{greeting()}. {name} is online. How can I help?")
    mouth = VoiceOutput(tts, name, on_spoken=getattr(recorder, "mark_stale", None))
    ears.say = mouth.say  # "Echo?" -> "Yes?"
    if listen.mode in ("hotkey", "both") and listen.hotkey and os.name == "nt":
        start_hotkey(listen.hotkey, ears, mouth, control)
    return ears, mouth


def build_wake_listener(settings: Settings):
    """The offline "Hey Echo, come online" check, or None (then Echo never sleeps)."""
    listen = settings.listen
    if not listen.offline_wake or listen.mode == "always":
        return None
    from echo.speech.wake_phrase import OfflineWakeListener, resolve_model_dir

    path = Path(listen.wake_model_path)
    model_dir = resolve_model_dir(path if path.is_absolute() else PROJECT_ROOT / path)
    if model_dir is None:
        log.warning("sleep mode off: no offline Whisper model at %s", path)
        return None
    try:
        from echo.speech.stt.local_whisper import LocalWhisperSpeechToText
    except ImportError:
        log.warning("sleep mode off: run pip install -e .[speech]")
        return None
    stt = LocalWhisperSpeechToText(model_dir, "en", prompt=None, threads=2)

    def preload() -> None:  # ~1 s; done in the background so start-up isn't slower
        try:
            stt._load()
        except Exception as exc:
            log.warning("offline wake model failed to load: %s", exc)

    threading.Thread(target=preload, name="wake-model", daemon=True).start()
    return OfflineWakeListener(stt)


def build_tts(settings: Settings):
    """SAPI (can be stopped mid-sentence by the hotkey), else pyttsx3 - same Windows voices."""
    provider = settings.tts.provider
    if provider == "sapi":
        try:
            from echo.speech.tts.sapi_tts import SapiTextToSpeech

            return SapiTextToSpeech(settings.tts.rate)
        except Exception as exc:
            log.warning("SAPI voice unavailable (%s); using pyttsx3", exc)
            provider = "pyttsx3"
    if provider == "pyttsx3":
        from echo.speech.tts.pyttsx3_tts import Pyttsx3TextToSpeech

        return Pyttsx3TextToSpeech(settings.tts.rate)
    raise ConfigError(f"Unknown text-to-speech provider: {settings.tts.provider}")


BACKUP_HOTKEYS = ("ctrl+alt+e", "ctrl+shift+space", "ctrl+alt+f12")


def start_hotkey(spec: str, ears, mouth, control=None) -> None:
    """One key: stop Echo talking AND listen to the next sentence (no wake word).
    While Echo is working on a screen task, the same key stops the task."""
    from echo.channels.hotkey import GlobalHotkey

    def pressed() -> None:
        mouth.stop()
        if control is not None and control.running:
            control.stop("you pressed the hotkey")
            print("(stopping the task)")
            return
        ears.arm()
        try:
            import winsound

            winsound.Beep(880, 80)  # short "I'm listening" cue
        except Exception:
            pass
        print("(listening - go ahead)")

    # Another app may already own the key (Ctrl+Alt+Space was taken on the dev PC):
    # fall back to the first free backup and say which one is active.
    for candidate in dict.fromkeys([spec, *BACKUP_HOTKEYS]):
        try:
            hotkey = GlobalHotkey(candidate, pressed).start()
        except ValueError as exc:
            log.warning("hotkey %r not valid: %s", candidate, exc)
            continue
        if not hotkey.failed:
            note = "" if candidate == spec else f" ({spec} is used by another app)"
            print(f"(Press {candidate} to talk to Echo, or to stop it mid-sentence{note}.)")
            return
    log.warning("no free hotkey found; push-to-talk is off (the wake word still works)")


def build_recorder(settings: Settings):
    """Silero VAD recorder, or the old energy recorder if the model can't be loaded."""
    from echo.speech.recorder import EnergyRecorder, SileroRecorder

    cfg = settings.audio
    if cfg.vad == "energy":
        return EnergyRecorder(cfg)
    if cfg.vad != "silero":
        raise ConfigError(f"Unknown [audio].vad: {cfg.vad}")
    try:
        from echo.speech.vad import SileroVAD, ensure_silero_model

        path = Path(cfg.vad_model_path)
        path = path if path.is_absolute() else PROJECT_ROOT / path
        return SileroRecorder(cfg, SileroVAD(ensure_silero_model(path)))
    except Exception as exc:  # missing onnxruntime, no network for first download, ...
        log.warning("Silero VAD unavailable (%s); using the energy recorder", exc)
        print("(Speech detection model unavailable - using basic loudness detection.)")
        return EnergyRecorder(cfg)


def build_stt_engine(
    name: str, settings: Settings, notices: ServiceNotices | None = None, vocabulary=None
) -> SpeechToText | None:
    """Build one STT engine by name, or None if it can't run here (no key / no model)."""
    cfg = settings.stt
    from echo.speech.stt.guard import vocabulary_prompt

    # A VocabularyProvider (names from saved facts) is re-read every turn; else fixed words.
    prompt = vocabulary.prompt if vocabulary is not None else vocabulary_prompt(cfg.vocabulary)

    if name == "groq":
        key = os.environ.get(cfg.groq_api_key_env, "").strip()
        if not key:
            log.warning("STT 'groq' skipped: %s is not set", cfg.groq_api_key_env)
            return None
        from echo.speech.stt.whisper_api import WhisperAPISpeechToText

        return WhisperAPISpeechToText(key, cfg.groq_base_url, cfg.groq_model, cfg.language,
                                      prompt, cfg.groq_timeout, notices=notices)
    if name == "local":
        path = Path(cfg.local_model_path)
        path = path if path.is_absolute() else PROJECT_ROOT / path
        if not (path / "model.bin").exists():
            log.warning("STT 'local' skipped: no Whisper model at %s", path)
            return None
        try:
            from echo.speech.stt.local_whisper import LocalWhisperSpeechToText
        except ImportError:
            log.warning("STT 'local' skipped: run pip install -e .[speech]")
            return None
        return LocalWhisperSpeechToText(path, cfg.language, prompt, cfg.local_threads)
    if name == "google":
        from echo.speech.stt.google import GoogleSpeechToText

        return GoogleSpeechToText(cfg.language)
    raise ConfigError(f"Unknown speech-to-text provider: {name}")


def build_stt(
    settings: Settings, notices: ServiceNotices | None = None, vocabulary=None
) -> SpeechToText:
    from echo.speech.stt.fallback import FallbackSpeechToText

    engines = []
    for name in settings.stt.providers:
        try:
            engine = build_stt_engine(name, settings, notices, vocabulary)
        except ConfigError:
            raise
        except Exception as exc:  # one broken engine must never stop Echo from starting
            log.warning("STT %r skipped: %s", name, exc)
            continue
        if engine is not None:
            engines.append((name, engine))
    if not engines:
        raise ConfigError("No speech-to-text engine is available. Check [stt].providers.")
    log.info("speech-to-text order: %s", " -> ".join(n for n, _ in engines))
    return FallbackSpeechToText(engines, notices)


def offline_recall(context_provider):
    """For the offline brain: answer straight from the best local passage, if one is relevant."""
    retriever = getattr(context_provider, "retriever", None)
    if retriever is None:
        return None
    from echo.knowledge.memory import second_person
    from echo.knowledge.retriever import source_label

    def recall(question: str) -> str | None:
        hits = retriever.search(question, k=1)
        if not hits:
            return None
        hit = hits[0]
        text = " ".join(hit.text.split())
        text = text if len(text) <= 300 else text[:297].rsplit(" ", 1)[0] + "..."
        if hit.kind == "fact":
            return "You told me: " + second_person(text)
        return f"From {source_label(hit)}: {text}"

    return recall


def build_brain(
    settings: Settings,
    executor: ToolExecutor,
    registry: SkillRegistry,
    notices: ServiceNotices | None = None,
    context_provider=None,
) -> Brain:
    cfg = settings.brain
    rules = RuleBasedBrain(
        executor, settings.assistant.name, recall=offline_recall(context_provider)
    )

    if cfg.provider == "rules":
        return rules
    if cfg.provider != "openai":
        raise ConfigError(f"Unknown brain provider: {cfg.provider}")

    from echo.brain.openai_brain import OpenAIBrain

    # Offer the LLM only the tools that fit each request (uses the local embedding model).
    tool_selector = None
    embedder = getattr(getattr(context_provider, "retriever", None), "embedder", None)
    if embedder is not None:
        from echo.brain.tool_selection import ToolSelector

        tool_selector = ToolSelector(embedder.embed_query, embedder.embed_documents)

    # Primary LLM, then [brain.backup], then (optionally) the offline rules.
    chain: list[Brain] = []
    for label, llm_cfg in (("primary", cfg), ("backup", cfg.backup)):
        if llm_cfg is None:
            continue
        api_key = os.environ.get(llm_cfg.api_key_env, "").strip()
        if not api_key:
            log.warning("%s brain skipped: %s is not set", label, llm_cfg.api_key_env)
            continue
        chain.append(
            OpenAIBrain(
                executor,
                registry,
                llm_cfg.model,
                cfg.system_prompt,  # one persona, whichever LLM answers
                api_key=api_key,
                base_url=llm_cfg.base_url or None,
                fallback_models=llm_cfg.fallback_models,
                extra_body=llm_cfg.extra_body,
                timeout=llm_cfg.timeout,
                name=f"{label}:{llm_cfg.model}",
                notices=notices,
                context_provider=context_provider,
                tool_selector=tool_selector,
            )
        )

    if not chain:
        print("(No LLM API key found in .env - running in offline keyword mode.)")
        return rules
    if cfg.fallback_to_rules:
        chain.append(rules)
    brain = chain[-1]
    for earlier in reversed(chain[:-1]):
        brain = FallbackBrain(earlier, brain, notices)
    return brain


def build_vocabulary(settings: Settings, context_provider):
    """[stt].vocabulary, plus (only if [stt].learn_names_from_facts) names from saved facts."""
    from echo.knowledge.vocabulary import VocabularyProvider

    facts = None
    if settings.stt.learn_names_from_facts:
        facts = getattr(context_provider, "facts", None)
    texts = (lambda: [f.text for f in facts.all()]) if facts is not None else None
    return VocabularyProvider(settings.stt.vocabulary, texts)


def language_models(brain: Brain) -> list:
    """The brain's cloud LLMs, primary first, then the backups."""
    from echo.brain.openai_brain import OpenAIBrain

    llms: list[OpenAIBrain] = []
    node = brain
    while node is not None:
        candidate = getattr(node, "primary", node)
        if isinstance(candidate, OpenAIBrain):
            llms.append(candidate)
        node = getattr(node, "fallback", None)
    return llms


def make_summariser(brain: Brain):
    """Summarise a transcript with the same LLMs as the brain (primary, then backup)."""
    from echo.knowledge.episodes import SUMMARY_INSTRUCTIONS

    llms = language_models(brain)
    if not llms:
        return None  # offline: EpisodeMemory falls back to an extractive summary

    def summarise(transcript: str) -> str:
        transcript = transcript[-6000:]  # keep requests small for free-tier limits
        last_error: Exception | None = None
        for llm in llms:
            try:
                completion = llm.client.chat.completions.create(
                    model=llm.model,
                    messages=[{"role": "system", "content": SUMMARY_INSTRUCTIONS},
                              {"role": "user", "content": transcript}],
                    **({"extra_body": llm.extra_body} if llm.extra_body else {}),
                )
                text = (completion.choices[0].message.content or "").strip()
                if text:
                    return text
            except Exception as exc:
                last_error = exc
        raise RuntimeError(f"no LLM could summarise: {last_error}")

    return summarise


def make_agent_chat(brain: Brain):
    """(messages, tools) -> the model's reply message, for the agent loop. The primary
    LLM first; if it fails (e.g. a rate limit), the backups; else the last error."""
    llms = language_models(brain)
    if not llms:
        return None

    def chat(messages: list[dict], tools: list[dict]):
        last_error: Exception | None = None
        for llm in llms:
            body = dict(llm.extra_body)
            if llm.fallback_models:
                body["models"] = [llm.model, *llm.fallback_models]
            try:
                completion = llm._create(model=llm.model, messages=messages, tools=tools,
                                         **({"extra_body": body} if body else {}))
                return completion.choices[0].message
            except Exception as exc:
                log.info("agent: %s failed: %s", llm.name, exc)
                if classify(exc).kind is FailureKind.RATE_LIMIT_MINUTE:
                    # The backups are much weaker at screen work: let the loop wait for
                    # this model's minute to pass instead.
                    raise
                last_error = exc
        raise last_error  # type: ignore[misc]

    return chat


def build_agent(settings: Settings, registry: SkillRegistry, policy: PermissionPolicy,
                brain: Brain, ears, mouth, control) -> None:
    """Phase 5: register do_task_on_screen (Windows, an LLM and comtypes needed)."""
    cfg = settings.agent
    if not cfg.enabled or os.name != "nt":
        return
    chat = make_agent_chat(brain)
    if chat is None:
        log.info("screen tasks need a cloud language model; not available")
        return
    try:
        from echo.agent.actions import WindowsDesktop
        from echo.agent.control import StopListener
        from echo.agent.guard import Guard
        from echo.agent.loop import OPENERS, AgentLoop, Budget
        from echo.agent.perception import UIAReader
        from echo.agent.skills import AgentSession, register_agent_skills
        from echo.agent.task import ScreenTasks, register_task_skill

        reader = UIAReader(cfg.max_elements)
    except Exception as exc:  # comtypes missing: pip install -e .[agent]
        log.info("screen tasks not available: %s", exc)
        return
    desktop = WindowsDesktop()
    desktop.should_stop = lambda: control.stopped
    session = AgentSession(reader, desktop, Guard(cfg.autonomy, tuple(cfg.trusted_apps)))
    tools = register_agent_skills(SkillRegistry(), session)
    for name in sorted(OPENERS | {"take_note"}):
        if (skill := registry.get(name)) is not None:
            tools.register(skill)
    loop = AgentLoop(chat, ToolExecutor(tools, policy), tools, session, control,
                     Budget(cfg.max_steps, float(cfg.max_seconds)), say=mouth.say,
                     log_folder=resolve_path(cfg.screenshots_folder).parent / "tasks",
                     keep_days=cfg.keep_screenshots_days)

    listener = None
    recorder = getattr(ears, "recorder", None)
    if recorder is not None:
        wake = getattr(ears, "wake_listener", None)
        stt = wake.stt if wake is not None else ears.stt  # offline when possible
        listener = StopListener(recorder, stt, control, on_stop=mouth.stop)
    hint = " Say stop, or press the hotkey, to stop me." if recorder is not None else ""
    register_task_skill(registry, ScreenTasks(loop, session, control, listener,
                                              say=mouth.say, stop_hint=hint))
    log.info("screen tasks: on (%s)", cfg.autonomy)


def documents_folder() -> Path:
    onedrive_docs = Path.home() / "OneDrive" / "Documents"
    return onedrive_docs if onedrive_docs.is_dir() else Path.home() / "Documents"


def notes_folder(settings: Settings) -> Path:
    if settings.files.notes_folder:
        return resolve_path(settings.files.notes_folder)
    return documents_folder() / "Echo Notes"


def resumes_folder(settings: Settings) -> Path:
    if settings.resumes.folder:
        return resolve_path(settings.resumes.folder)
    return documents_folder() / "Echo Resumes"


def build_resumes(settings: Settings, registry: SkillRegistry, brain: Brain) -> None:
    """Phase 8: resume-to-job matching and the job list (needs a cloud language model)."""
    if not settings.resumes.enabled:
        return
    ask = make_ask_llm(brain)
    if ask is None:
        return
    from echo.resumes.drafts import DraftWriter
    from echo.resumes.jobs import JobList
    from echo.resumes.match import ResumeMatcher
    from echo.resumes.skills import register_resume_skills

    folder = resumes_folder(settings)
    try:
        folder.mkdir(parents=True, exist_ok=True)   # so it's there to copy resumes into
    except OSError as exc:
        log.warning("resumes folder: %s", exc)
    jobs = JobList(folder / "Job list.csv")
    matcher = ResumeMatcher(folder, ask, jobs)
    register_resume_skills(registry, matcher, jobs, DraftWriter(matcher, ask))
    log.info("resume helper: on (reads only %s)", folder.name)


def connect_accounts(settings: Settings) -> dict:
    """Whichever calendar/email accounts are available: classic Outlook, Google."""
    cfg = settings.accounts
    accounts: dict = {}
    if cfg.outlook and os.name == "nt":
        try:
            from echo.accounts.outlook import OutlookAccount

            allowed = list(cfg.outlook_accounts) + [
                a for a in os.environ.get("ECHO_OUTLOOK_ACCOUNTS", "").split(",") if a.strip()]
            accounts["outlook"] = OutlookAccount(allowed=allowed)
        except Exception as exc:
            log.info("Outlook not available: %s", exc)
    if cfg.google:
        try:
            from echo.accounts.google import GoogleAccount

            google = GoogleAccount.from_token(resolve_path(cfg.folder) / "google_token.json")
            if google is not None:
                accounts["google"] = google
        except ImportError:
            log.info("Google: pip install -e .[google], then python -m echo.accounts connect "
                     "google")
        except Exception as exc:
            log.warning("Google account not available: %s", exc)
    return accounts


def register_accounts(settings: Settings, registry: SkillRegistry) -> dict:
    from echo.skills.account_skills import register_account_skills

    accounts = connect_accounts(settings)
    if accounts:
        log.info("calendar/email accounts: %s", ", ".join(accounts))
    register_account_skills(registry, accounts)
    return accounts


def register_media_notes(settings: Settings, registry: SkillRegistry) -> None:
    """Any Start-menu app, Spotify / YouTube music, quick notes (Phase 4.2)."""
    from echo.skills.media_notes_skills import register_media_notes_skills

    finder = None
    if settings.system.enabled and os.name == "nt":
        from echo.system.apps import AppFinder

        finder = AppFinder()
    register_media_notes_skills(registry, finder,
                                notes_folder(settings) if settings.files.enabled else None)


def build_files(settings: Settings, registry: SkillRegistry):
    """File access limited to [files].allowed_folders; registers list/find/read/open skills."""
    cfg = settings.files
    if not cfg.enabled:
        return None
    from echo.files.access import FileAccess, set_private_words
    from echo.skills.file_skills import register_file_skills

    set_private_words(cfg.private_words)
    roots = list(dict.fromkeys(resolve_path(f).resolve() for f in cfg.allowed_folders))
    access = FileAccess([r for r in roots if r.is_dir()],
                        excluded=[PROJECT_ROOT, resolve_path(settings.knowledge.db_path).parent,
                                  resumes_folder(settings)],  # only the resume skills read it
                        max_read_chars=cfg.max_read_chars)
    if not access.roots:
        log.warning("file access: none of the allowed folders exist")
        return None
    register_file_skills(registry, access)
    from echo.skills.file_action_skills import register_file_action_skills

    def refresh_index_soon() -> None:
        # A file was deleted/moved/renamed: update the document index in the background,
        # so Echo doesn't answer from a file that's gone.
        refresh = getattr(access, "refresh_index", None)
        if refresh is not None:
            refresh()

    register_file_action_skills(registry, access, on_change=refresh_index_soon)
    log.info("file access: %s", ", ".join(access.label(r) for r in access.roots))
    return access


def index_folders(settings: Settings, store, embedder, access=None, progress=None):
    """Index the knowledge folder and (if enabled) the allowed folders in place."""
    from echo.files.access import is_sensitive_name, is_sensitive_text
    from echo.knowledge import ocr
    from echo.knowledge.ingest import ingest_folders

    cfg = settings.knowledge
    ocr.set_enabled(cfg.ocr)
    folders = [resolve_path(cfg.folder)]
    if access is not None and settings.files.index_in_place:
        folders += access.roots
    return ingest_folders(
        store, embedder, folders, exclude=cfg.exclude, max_file_mb=cfg.max_file_mb,
        chunk_words=cfg.chunk_words, overlap_words=cfg.overlap_words, progress=progress,
        skip_path=lambda p: "private" if is_sensitive_name(p) else None,
        skip_text=lambda t: "looks personal" if is_sensitive_text(t) else None,
        prune_dir=(access.is_excluded if access is not None else None),
    )


def start_background_indexing(settings: Settings, embedder, access,
                              delay_seconds: float = 0.0) -> None:
    """Keep the in-place index fresh without blocking the conversation: once at startup,
    then every [files].reindex_minutes, so files added while Echo runs are picked up.
    Unchanged files cost only a stat() each, so a refresh takes seconds."""
    import threading
    import time as _time

    def run() -> None:
        from echo.knowledge.store import KnowledgeStore

        if delay_seconds:
            _time.sleep(delay_seconds)  # let Echo start up first (memory, CPU)
        while True:
            try:
                store = KnowledgeStore(resolve_path(settings.knowledge.db_path), embedder.name,
                                       embedder.dim)
                report = index_folders(settings, store, embedder, access)
                store.close()
                log.info("background indexing done: %s", report.summary())
                changed = len(report.added) + len(report.updated)
                if changed or report.removed:
                    print(f"(Your documents changed: {changed} new or updated, "
                          f"{len(report.removed)} removed. I'm up to date.)")
            except Exception:
                log.exception("background indexing failed")
            minutes = settings.files.reindex_minutes
            if minutes <= 0:
                return
            _time.sleep(minutes * 60)

    threading.Thread(target=run, name="echo-indexer", daemon=True).start()


def make_ask_llm(brain: Brain):
    """prompt -> text with the brain's LLMs (primary first, then the backups)."""
    llms = language_models(brain)
    if not llms:
        return None

    def ask(prompt: str) -> str:
        last_error: Exception | None = None
        for llm in llms:
            try:
                completion = llm.client.chat.completions.create(
                    model=llm.model, messages=[{"role": "user", "content": prompt}],
                    **({"extra_body": llm.extra_body} if llm.extra_body else {}),
                )
                text = (completion.choices[0].message.content or "").strip()
                if text:
                    return text
            except Exception as exc:
                last_error = exc
        raise RuntimeError(f"no LLM answered: {last_error}")

    return ask


def build_study(settings: Settings, registry: SkillRegistry, brain: Brain, ears, mouth,
                context_provider, control=None, accounts: dict | None = None) -> None:
    """Phase 7: "quiz me on the Union-Find slides" and "explain path compression" (need the
    knowledge index) and "take notes for this class" (needs the microphone). All need a
    cloud language model."""
    cfg = settings.study
    if not cfg.enabled:
        return
    from echo.study import register_study_skills
    from echo.study.plan import StudyPlanner, parse_hours

    calendars = [a for a in (accounts or {}).values() if hasattr(a, "events")]
    planner = StudyPlanner(calendars, parse_hours(cfg.study_hours)) if calendars else None
    ask = make_ask_llm(brain)
    if ask is None:   # the planner needs no language model
        register_study_skills(registry, planner=planner)
        return

    quiz = build_quiz(settings, ask, ears, mouth, context_provider)
    explainer = None
    if quiz is not None:
        from echo.study.explain import Explainer

        explainer = Explainer(quiz.search, ask, quiz.source_label)
    lecture = build_lecture_notes(settings, ask, ears, mouth, control)
    register_study_skills(registry, quiz, cfg.quiz_questions, lecture, explainer, planner)
    log.info("study helper: quiz and explain %s, lecture notes %s, study plans %s",
             "on" if quiz else "off", "on" if lecture else "off", "on" if planner else "off")


def build_quiz(settings: Settings, ask, ears, mouth, context_provider):
    retriever = getattr(context_provider, "retriever", None)
    if retriever is None:
        return None
    from echo.knowledge.retriever import source_label
    from echo.study.quiz import Quiz
    from echo.ui.orb import OrbState
    from echo.ui.presence import presence

    def search(topic: str) -> list:
        # A little below the usual bar: "union find" should still find the slides.
        return retriever.search(topic, k=6, min_score=retriever.min_score - 0.04)

    def hear() -> str | None:
        replied = getattr(ears, "replied", None)
        if replied is not None:
            replied()  # answers don't need "Echo" first
        with presence().busy(OrbState.LISTENING):
            return ears.hear()

    return Quiz(search, ask, lambda text: mouth.say(text), hear, source_label,
                answer_seconds=float(settings.study.answer_seconds))


def build_lecture_notes(settings: Settings, ask, ears, mouth, control):
    """Needs the microphone and somewhere to save notes. Speech is transcribed on this PC
    (the wake word's offline Whisper) unless [study].lecture_speech = "cloud"."""
    recorder = getattr(ears, "recorder", None)
    if recorder is None or not settings.files.enabled:
        return None
    if settings.study.lecture_speech == "cloud":
        stt = ears.stt
    else:
        wake = getattr(ears, "wake_listener", None)
        stt = getattr(wake, "stt", None)
        if stt is None:
            log.info("lecture notes: off (they need the offline Whisper model; or set "
                     '[study] lecture_speech = "cloud")')
            return None
    from echo.study.lecture import LectureNotes
    from echo.ui.orb import OrbState
    from echo.ui.presence import presence

    def record(first: bool):
        # Keep every frame between pieces (flush only once, to drop Echo's own voice).
        return recorder.record(max_wait=30, flush=first, announce=False)

    notes = LectureNotes(record, stt.transcribe, ask, lambda text: mouth.say(text),
                         notes_folder(settings), control,
                         max_minutes=settings.study.lecture_max_minutes)

    def run(course=None) -> str:
        with presence().busy(OrbState.WORKING):   # a small badge in the corner, not a light
            return LectureNotes.run(notes, course)  # in the middle of class

    notes.run = run
    return notes


def build_knowledge(settings: Settings, registry: SkillRegistry, access=None):
    """Open the local knowledge index; register its skills; return the context provider.

    Returns None (and Echo works exactly as before) if knowledge is disabled or the
    optional `rag` dependencies are missing.
    """
    cfg = settings.knowledge
    if not cfg.enabled:
        return None
    try:
        from echo.knowledge.context import ContextBuilder
        from echo.knowledge.embedder import FastEmbedEmbedder
        from echo.knowledge.episodes import EpisodeMemory
        from echo.knowledge.memory import FactMemory
        from echo.knowledge.retriever import Retriever
        from echo.knowledge.store import KnowledgeStore
        from echo.skills.knowledge_skills import register_knowledge_skills

        embedder = FastEmbedEmbedder(cfg.embed_model, resolve_path(cfg.model_cache))
        store = KnowledgeStore(resolve_path(cfg.db_path), embedder.name, embedder.dim)
    except Exception as exc:
        log.warning("personal knowledge disabled: %s", exc)
        return None

    retriever = Retriever(store, embedder, cfg.min_score)
    folder = resolve_path(cfg.folder)

    def refresh() -> str:
        report = index_folders(settings, store, embedder, access)
        return f"Re-indexed your documents: {report.summary()}."

    episodes = None
    if settings.memory.save_conversations:
        episodes = EpisodeMemory(store, embedder, None, settings.memory.min_user_turns)
    facts = FactMemory(store, embedder)
    indexed = list(access.roots) if access is not None and settings.files.index_in_place else []
    labels = [access.label(r) for r in indexed] if indexed else None
    register_knowledge_skills(registry, retriever, refresh, facts, folder, episodes,
                              indexed_folders=labels)
    stats = store.stats()
    log.info("knowledge: %(files)d files, %(facts)d facts, %(chunks)d chunks", stats)
    if indexed and settings.files.index_on_start:
        # Start 30 s after launch: reading big PDFs while the speech models load
        # can exhaust RAM on a busy PC.
        start_background_indexing(settings, embedder, access, delay_seconds=30)
    if access is not None:
        access.refresh_index = lambda: start_background_indexing(
            dataclasses.replace(settings, files=dataclasses.replace(settings.files,
                                                                    reindex_minutes=0)),
            embedder, access)
    context = ContextBuilder(retriever, cfg.top_k, cfg.max_context_chars)
    context.episodes = episodes  # picked up by build_assistant (summariser) and the main loop
    context.facts = facts        # names in facts become speech-recognition hints
    return context


def build_orb(settings: Settings, ears, mouth, brain) -> None:
    """The blue light on screen (Phase 6). Optional: without PySide6 or if it fails to
    start, Echo simply runs without it."""
    if not settings.orb.enabled or os.name != "nt":
        return
    try:
        import PySide6  # noqa: F401
    except ImportError:
        log.info("orb: off (install the orb extra: pip install -e .[orb])")
        return
    import atexit

    from echo.ui.orb import OrbState
    from echo.ui.presence import OrbPresence, set_presence

    try:
        orb = OrbPresence(awake=lambda: not getattr(ears, "asleep", False),
                          size=settings.orb.size)
    except Exception:
        log.exception("orb: could not start; carrying on without it")
        return
    set_presence(orb)
    atexit.register(orb.stop)
    tts = getattr(mouth, "tts", None)
    if tts is not None and hasattr(tts, "on_level"):
        tts.on_level = orb.set_level   # the orb pulses with the voice
    recorder = getattr(ears, "recorder", None)
    if recorder is not None and hasattr(recorder, "on_frame"):
        from echo.ui.orb import loudness

        def ripple(frame) -> None:
            # Your voice ripples the orb while it listens (Echo's own voice drives it while
            # talking). A little room noise is taken off so silence stays calm.
            if not getattr(tts, "speaking", False):
                orb.set_level(max(0.0, loudness(frame) - 0.06) * 1.6)

        recorder.on_frame = ripple
    say, respond = mouth.say, brain.respond

    def say_with_orb(text: str) -> None:
        with orb.busy(OrbState.SPEAKING):
            say(text)

    def respond_with_orb(conversation):
        with orb.busy(OrbState.THINKING):
            return respond(conversation)

    mouth.say = say_with_orb
    brain.respond = respond_with_orb
    if hasattr(ears, "say"):
        ears.say = mouth.say   # the wake greeting and "Yes?" pulse too


def build_interrupter(settings: Settings, ears, mouth, control) -> None:
    """Say "stop" or "Echo, wait" while Echo talks to cut it off. Checked offline only."""
    recorder = getattr(ears, "recorder", None)
    stt = getattr(getattr(ears, "wake_listener", None), "stt", None)
    if not settings.listen.interrupt_by_voice or stt is None:
        return
    if recorder is None or not hasattr(recorder, "window"):   # needs the always-on recorder
        return
    if not hasattr(mouth, "stop"):
        return
    from echo.speech import aec
    from echo.speech.interrupt import Interrupter

    canceller = None
    tts = getattr(mouth, "tts", None)
    if aec.available() and tts is not None and hasattr(tts, "on_audio"):
        try:
            canceller = aec.EchoCanceller()
            tts.on_audio = canceller.played   # Echo plays its voice and shares each chunk
        except Exception:
            log.exception("echo cancellation could not start; interrupting without it")
    say = mouth.say
    listening_say = Interrupter(recorder, stt, mouth.stop, canceller=canceller).wrap(say)

    def say_maybe_listening(text: str) -> None:
        if control is not None and control.running:
            return say(text)   # a task's own "stop" listener has the microphone
        return listening_say(text)

    mouth.say = say_maybe_listening
    log.info("interrupt by voice: on (%s)", "with echo cancellation" if canceller
             else "no echo cancellation: pip install -e .[aec]")


def build_assistant(settings: Settings, text_mode: bool = False) -> Assistant:
    notices = ServiceNotices(settings.notices.spoken, settings.notices.usage_warning)
    registry = register_builtin_skills(SkillRegistry())
    access = build_files(settings, registry)
    if settings.system.enabled and os.name == "nt":
        from echo.skills.system_skills import register_system_skills
        from echo.system.windows import WindowsSystem

        register_system_skills(registry, WindowsSystem())
    register_media_notes(settings, registry)
    accounts = register_accounts(settings, registry)
    context_provider = build_knowledge(settings, registry, access)
    from echo.agent.control import TaskControl

    control = TaskControl()
    ears, mouth = build_channels(settings, text_mode, notices,
                                 build_vocabulary(settings, context_provider), control)

    assistant_ref: list[Assistant] = []

    def confirm(question: str) -> bool:
        if control.running:  # mid-task: the "stop" listener lets go of the microphone
            with control.question():
                return assistant_ref[0].ask_yes_no(question)
        return assistant_ref[0].ask_yes_no(question)

    policy = PermissionPolicy(confirm if settings.safety.confirm_by_voice else None)
    executor = ToolExecutor(registry, policy)
    brain = build_brain(settings, executor, registry, notices, context_provider)
    build_agent(settings, registry, policy, brain, ears, mouth, control)
    build_study(settings, registry, brain, ears, mouth, context_provider, control,
                accounts)
    build_resumes(settings, registry, brain)

    if not text_mode:
        build_orb(settings, ears, mouth, brain)
        build_interrupter(settings, ears, mouth, control)

    episodes = getattr(context_provider, "episodes", None)
    if episodes is not None:
        episodes.summariser = make_summariser(brain)
        try:
            done = episodes.summarise_pending()  # sessions cut short last time
            if done:
                log.info("summarised %d earlier conversation(s)", done)
        except Exception:
            log.exception("could not summarise earlier conversations")

    assistant = Assistant(
        settings.assistant.name,
        ears,
        mouth,
        brain,
        Conversation(max_messages=settings.brain.max_history),
        notices=notices,
        episodes=episodes,
    )
    assistant_ref.append(assistant)
    return assistant
