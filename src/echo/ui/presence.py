"""Tells the orb what Echo is doing. The orb runs in its own process, so drawing it can
never slow Echo down, and if it fails, Echo carries on without it.

Echo's parts call `presence()` and use it without caring whether an orb exists:

    with presence().busy(OrbState.THINKING):
        reply = brain.respond(...)
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from echo.ui.orb import OrbState

log = logging.getLogger(__name__)
STATES = list(OrbState)


class Presence:
    """No orb: every call does nothing. Also the base for the real one."""

    def set_level(self, level: float) -> None:
        pass

    @contextmanager
    def busy(self, state: OrbState) -> Iterator[None]:
        yield

    def stop(self) -> None:
        pass


class OrbPresence(Presence):
    """Shares Echo's state with the orb process. While Echo isn't busy, the orb rests:
    hidden when Echo is asleep, listening when it's awake."""

    def __init__(self, awake: Callable[[], bool], size: int = 260,
                 start_process: bool = True) -> None:
        import multiprocessing

        ctx = multiprocessing.get_context("spawn")
        self._state = ctx.Value("i", STATES.index(OrbState.HIDDEN), lock=False)
        self._level = ctx.Value("d", 0.0, lock=False)
        self._awake = awake
        self._busy: list[OrbState] = []
        self._lock = threading.Lock()
        self._running = True
        self.process = None
        if start_process:
            from echo.ui.orb import run_orb_process

            self.process = ctx.Process(target=run_orb_process, name="echo-orb", daemon=True,
                                       args=(self._state, self._level, size))
            self.process.start()
            log.info("orb: on")
        threading.Thread(target=self._rest_loop, name="orb-rest", daemon=True).start()

    @property
    def state(self) -> OrbState:
        return STATES[self._state.value]

    def _show(self, state: OrbState) -> None:
        self._state.value = STATES.index(state)

    def set_level(self, level: float) -> None:
        self._level.value = max(0.0, min(1.0, float(level)))

    @contextmanager
    def busy(self, state: OrbState) -> Iterator[None]:
        with self._lock:
            self._busy.append(state)
            self._show(self._on_top())
        try:
            yield
        finally:
            with self._lock:
                self._busy.remove(state)
                if self._busy:
                    self._show(self._on_top())
                else:
                    self.set_level(0.0)
                    self._show(self._resting())

    def _on_top(self) -> OrbState:
        """During a screen task the orb stays in its corner, even while Echo talks."""
        return OrbState.WORKING if OrbState.WORKING in self._busy else self._busy[-1]

    def _resting(self) -> OrbState:
        try:
            return OrbState.LISTENING if self._awake() else OrbState.HIDDEN
        except Exception:
            return OrbState.HIDDEN

    def _rest_loop(self) -> None:
        """Wake and sleep happen deep inside listening, so check a few times a second."""
        while self._running:
            with self._lock:
                if not self._busy:
                    self._show(self._resting())
            time.sleep(0.15)

    def stop(self) -> None:
        self._running = False
        self._show(OrbState.HIDDEN)
        if self.process is not None and self.process.is_alive():
            self.process.terminate()


_current: Presence = Presence()


def presence() -> Presence:
    return _current


def set_presence(value: Presence) -> None:
    global _current
    _current = value
