"""Input/output channels: how Echo hears the user and talks back.

Voice is the product; console exists for development and tests. Future channels
(a desktop overlay UI, a phone app, a websocket) implement the same two protocols.
"""

from echo.channels.base import InputChannel, OutputChannel

__all__ = ["InputChannel", "OutputChannel"]
