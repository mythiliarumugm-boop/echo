"""Load settings from config/settings.toml (or $ECHO_CONFIG) into typed dataclasses."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from echo.errors import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "settings.toml"


@dataclass(frozen=True)
class AssistantConfig:
    name: str = "Echo"


@dataclass(frozen=True)
class AudioConfig:
    sample_rate: int = 16000
    max_wait: float = 6.0
    max_length: float = 15.0
    silence_after: float = 0.7
    vad: str = "silero"  # "silero" (speech model) or "energy" (old loudness threshold)
    vad_model_path: str = "data/models/silero/silero_vad.onnx"
    vad_threshold: float = 0.5
    pre_roll: float = 0.3
    min_speech: float = 0.25
    input_device: str = ""  # "" = Windows default; or part of the mic's name, or its index
    continuation_wait: float = 4.0  # if a sentence sounds unfinished, wait this long for more
    max_continuations: int = 3


@dataclass(frozen=True)
class STTConfig:
    # Tried in order; unavailable ones (no key / no model on disk) are skipped at startup.
    providers: tuple[str, ...] = ("groq", "local", "google")
    language: str = "en-US"
    vocabulary: tuple[str, ...] = ("Echo",)  # words Whisper should expect (names, places)
    learn_names_from_facts: bool = False      # opt-in: add names from saved facts as hints
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "whisper-large-v3-turbo"
    groq_api_key_env: str = "GROQ_API_KEY"
    groq_timeout: float = 8.0
    local_model_path: str = "data/models/whisper/models--Systran--faster-whisper-small.en"
    local_threads: int = 8


@dataclass(frozen=True)
class TTSConfig:
    provider: str = "pyttsx3"
    rate: int = 175


@dataclass(frozen=True)
class BrainConfig:
    provider: str = "rules"
    model: str = "gpt-4o-mini"
    base_url: str = ""  # "" = api.openai.com; else any OpenAI-compatible endpoint
    api_key_env: str = "OPENAI_API_KEY"  # env var NAME holding the key, never the key
    fallback_models: tuple[str, ...] = ()  # OpenRouter only: tried in order if `model` fails
    extra_body: dict[str, Any] = field(default_factory=dict)  # provider-specific request options
    timeout: float = 10.0  # seconds before giving up on this brain and using the backup
    max_history: int = 20
    fallback_to_rules: bool = True
    system_prompt: str = "You are Echo, a helpful voice assistant. Keep replies short."
    backup: BrainConfig | None = None  # [brain.backup]: another LLM to try before the rules


@dataclass(frozen=True)
class SafetyConfig:
    confirm_by_voice: bool = True


@dataclass(frozen=True)
class NoticesConfig:
    spoken: bool = True          # say rate-limit / key / network problems out loud (once each)
    usage_warning: float = 0.1   # warn when this share of a daily free quota is left
    log_file: str = "logs/echo.log"  # "" to disable


@dataclass(frozen=True)
class KnowledgeConfig:
    enabled: bool = True
    folder: str = "~/EchoKnowledge"   # drop PDFs, Word docs, .txt and .md files here
    db_path: str = "data/echo.db"     # local index (git-ignored)
    embed_model: str = "BAAI/bge-small-en-v1.5"
    model_cache: str = "data/models/fastembed"
    exclude: tuple[str, ...] = ("~$*", "*.tmp", ".*")  # Office lock files, temp, hidden
    max_file_mb: float = 25.0
    chunk_words: int = 300
    overlap_words: int = 45
    ocr: bool = True                # read scanned / image-only PDF pages with Windows OCR
    min_score: float = 0.62        # relevance bar for adding a passage to the LLM context
    top_k: int = 4                 # passages added per question
    max_context_chars: int = 2400  # ~600 tokens; keeps requests inside free-tier limits


@dataclass(frozen=True)
class FilesConfig:
    enabled: bool = True
    # Echo can list / find / read / act on files ONLY inside these folders (missing ones skipped).
    allowed_folders: tuple[str, ...] = ("~/Downloads", "~/Documents", "~/OneDrive/Documents",
                                        "~/OneDrive/Desktop", "~/Desktop",
                                        "~/Pictures/Screenshots", "~/OneDrive/Pictures/Screenshots")
    index_in_place: bool = True       # (A) also index readable docs there, no copies made
    index_on_start: bool = True       # refresh that index in the background at startup
    reindex_minutes: float = 10.0     # ...and again every N minutes while Echo runs (0 = off)
    private_words: tuple[str, ...] = ()  # extra words that mark a file private, e.g. your name
    max_read_chars: int = 4000
    notes_folder: str = ""  # quick notes; "" = Documents\Echo Notes (OneDrive if present)


@dataclass(frozen=True)
class AccountsConfig:
    outlook: bool = True   # classic Outlook desktop app, if installed and signed in
    # Only these Outlook accounts (email addresses); empty = all. Also ECHO_OUTLOOK_ACCOUNTS
    # in .env (comma separated), which keeps your addresses out of the shared settings file.
    outlook_accounts: tuple[str, ...] = ()
    google: bool = True    # after: python -m echo.accounts connect google
    folder: str = "data/accounts"  # Google sign-in files (git-ignored)


@dataclass(frozen=True)
class ListenConfig:
    mode: str = "both"  # always | wake_word | hotkey | both
    wake_words: tuple[str, ...] = ("hey echo", "hi echo", "ok echo", "okay echo", "echo",
                                   "eko", "ekko", "ecko", "eco")
    follow_up_seconds: float = 15.0  # after a reply, no wake word needed for this long
    interrupt_by_voice: bool = True  # "stop" / "Echo, wait" cuts Echo off (offline check)
    hotkey: str = "ctrl+alt+e"  # push-to-talk, and stop Echo mid-sentence ("E" for Echo)
    # Sleep: "Hey Echo, come online" is checked ON THIS PC (offline Whisper base.en);
    # while asleep nothing is sent to the online speech service.
    offline_wake: bool = True
    wake_model_path: str = "data/models/whisper/models--Systran--faster-whisper-base.en"
    start_asleep: bool = False   # python -m echo --background always starts asleep
    idle_minutes: float = 10.0   # back to sleep after this long without a request


@dataclass(frozen=True)
class SystemConfig:
    enabled: bool = True  # volume, media, brightness, apps, windows, lock, sleep


@dataclass(frozen=True)
class MemoryConfig:
    save_conversations: bool = True  # summaries go into the local knowledge index
    min_user_turns: int = 2          # shorter sessions are not kept


@dataclass(frozen=True)
class AgentConfig:
    """Phase 5 desktop agent: Echo carrying out multi-step tasks on the screen."""
    enabled: bool = True
    # ask_each_step | ask_risky (safe steps run, risky ones ask) | trusted_apps
    autonomy: str = "ask_risky"
    # Apps (process names) where `trusted_apps` runs without questions.
    trusted_apps: tuple[str, ...] = ("notepad", "explorer", "winword", "chrome")
    # When a window describes too little of itself, send a screenshot to a vision model.
    cloud_screenshots: bool = True
    max_steps: int = 25          # actions per task
    max_seconds: int = 240       # working time per task
    max_elements: int = 80       # screen items shown to the model per step
    screenshots_folder: str = "data/agent/screens"  # local only; git-ignored
    keep_screenshots_days: int = 7

    def __post_init__(self) -> None:
        if self.autonomy not in AUTONOMY_LEVELS:
            raise ConfigError(f"[agent].autonomy must be one of {', '.join(AUTONOMY_LEVELS)}")


AUTONOMY_LEVELS = ("ask_each_step", "ask_risky", "trusted_apps")


@dataclass(frozen=True)
class OrbConfig:
    """Phase 6: the blue light on screen that listens, thinks and pulses with the voice."""
    enabled: bool = True
    size: int = 260   # pixels; it shrinks to a corner during screen tasks


@dataclass(frozen=True)
class StudyConfig:
    """Phase 7: quizzes from your own slides and notes."""
    enabled: bool = True
    quiz_questions: int = 5
    answer_seconds: int = 30   # how long Echo waits for each spoken answer
    lecture_speech: str = "local"   # "local" = offline Whisper (audio never leaves the PC)
    lecture_max_minutes: int = 180  # notes stop by themselves after this
    study_hours: str = "09:00-21:00"  # study sessions are planned inside these hours

    def __post_init__(self) -> None:
        if self.lecture_speech not in ("local", "cloud"):
            raise ConfigError('[study].lecture_speech must be "local" or "cloud"')
        from echo.study.plan import parse_hours

        try:
            parse_hours(self.study_hours)
        except ValueError as exc:
            raise ConfigError(f"[study].study_hours: {exc}") from exc


@dataclass(frozen=True)
class ResumesConfig:
    """Phase 8: resumes are read ONLY from this folder, only when you ask. Never submits."""
    enabled: bool = True
    folder: str = ""   # "" = Documents/Echo Resumes (created empty on first start)


@dataclass(frozen=True)
class Settings:
    assistant: AssistantConfig = field(default_factory=AssistantConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    stt: STTConfig = field(default_factory=STTConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)
    brain: BrainConfig = field(default_factory=BrainConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    notices: NoticesConfig = field(default_factory=NoticesConfig)
    knowledge: KnowledgeConfig = field(default_factory=KnowledgeConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    files: FilesConfig = field(default_factory=FilesConfig)
    system: SystemConfig = field(default_factory=SystemConfig)
    listen: ListenConfig = field(default_factory=ListenConfig)
    accounts: AccountsConfig = field(default_factory=AccountsConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    orb: OrbConfig = field(default_factory=OrbConfig)
    study: StudyConfig = field(default_factory=StudyConfig)
    resumes: ResumesConfig = field(default_factory=ResumesConfig)


def resolve_path(value: str) -> Path:
    """Expand ~ and make project-relative paths absolute."""
    path = Path(value).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


def _build(cls: type, section: str, data: dict[str, Any]) -> Any:
    values = data.get(section, {})
    known = {f.name for f in fields(cls)}
    unknown = set(values) - known
    if unknown:
        raise ConfigError(f"Unknown setting(s) in [{section}]: {', '.join(sorted(unknown))}")
    if "system_prompt" in values:
        values = {**values, "system_prompt": values["system_prompt"].strip()}
    for key in ("fallback_models", "providers", "vocabulary", "exclude", "allowed_folders",
                "private_words", "wake_words", "outlook_accounts", "trusted_apps"):
        if key in values:
            values = {**values, key: tuple(values[key])}
    if cls is BrainConfig and isinstance(values.get("backup"), dict):
        sub = f"{section}.backup"
        values = {**values, "backup": _build(BrainConfig, sub, {sub: values["backup"]})}
    return cls(**values)


def load_settings(path: str | Path | None = None) -> Settings:
    """Read settings from `path`, $ECHO_CONFIG, or the default file. Missing file = defaults."""
    config_path = Path(path or os.environ.get("ECHO_CONFIG") or DEFAULT_CONFIG_PATH)
    if not config_path.is_absolute():
        config_path = PROJECT_ROOT / config_path

    data: dict[str, Any] = {}
    if config_path.exists():
        try:
            data = tomllib.loads(config_path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"Could not parse {config_path}: {exc}") from exc

    return Settings(
        assistant=_build(AssistantConfig, "assistant", data),
        audio=_build(AudioConfig, "audio", data),
        stt=_build(STTConfig, "stt", data),
        tts=_build(TTSConfig, "tts", data),
        brain=_build(BrainConfig, "brain", data),
        safety=_build(SafetyConfig, "safety", data),
        notices=_build(NoticesConfig, "notices", data),
        knowledge=_build(KnowledgeConfig, "knowledge", data),
        memory=_build(MemoryConfig, "memory", data),
        files=_build(FilesConfig, "files", data),
        system=_build(SystemConfig, "system", data),
        listen=_build(ListenConfig, "listen", data),
        accounts=_build(AccountsConfig, "accounts", data),
        agent=_build(AgentConfig, "agent", data),
        orb=_build(OrbConfig, "orb", data),
        study=_build(StudyConfig, "study", data),
        resumes=_build(ResumesConfig, "resumes", data),
    )
