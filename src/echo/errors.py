"""Exception types. Messages on EchoError subclasses are safe to speak to the user."""


class EchoError(Exception):
    """Base class for errors Echo can explain out loud."""


class SpeechServiceError(EchoError):
    """The speech-to-text or text-to-speech service is unavailable."""


class BrainError(EchoError):
    """The reasoning backend (e.g. a cloud LLM) failed."""


class ConfigError(EchoError):
    """Settings are missing or invalid."""
