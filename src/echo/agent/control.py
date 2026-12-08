"""Stopping a task: "Echo, stop" or the hotkey, from any thread, at any moment.

`TaskControl` is shared by the agent loop (which checks it before every step and before
every typed character), the hotkey thread and `StopListener`, which listens for "stop"
while a task runs. Its microphone is shared with the questions Echo asks mid-task
("Should I click Send?"), so the listener steps aside while a question is asked.
"""

from __future__ import annotations

import contextlib
import logging
import re
import threading
import time
from collections.abc import Iterator

log = logging.getLogger(__name__)

_STOP = re.compile(r"\b(?:stop|cancel|abort|halt|enough|freeze)\b")
MAX_STOP_WORDS = 5


def is_stop_command(text: str) -> bool:
    """'Echo, stop', 'stop!', 'cancel that', 'okay stop now' - short and containing stop."""
    words = re.sub(r"[^a-z' ]", " ", (text or "").lower()).split()
    return 0 < len(words) <= MAX_STOP_WORDS and bool(_STOP.search(" ".join(words)))


class TaskControl:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._running = threading.Event()
        self.reason = ""
        self.mic_lock = threading.Lock()      # the StopListener and Echo's questions share it
        self._asking = threading.Event()

    # -- the task ------------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._running.is_set()

    def begin(self) -> None:
        self._stop.clear()
        self.reason = ""
        self._running.set()

    def end(self) -> None:
        self._running.clear()
        self._stop.clear()

    def stop(self, reason: str = "you said stop") -> None:
        if self.running and not self._stop.is_set():
            self.reason = reason
            log.info("task stop requested: %s", reason)
            self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def wait(self, seconds: float) -> bool:
        """Sleep, waking early on stop. True if stopped."""
        return self._stop.wait(max(0.0, seconds))

    # -- sharing the microphone ------------------------------------------------------------
    @property
    def asking(self) -> bool:
        return self._asking.is_set()

    @contextlib.contextmanager
    def question(self) -> Iterator[None]:
        """Echo is asking the user something: the stop listener lets go of the mic."""
        self._asking.set()
        try:
            with self.mic_lock:
                yield
        finally:
            self._asking.clear()


class StopListener:
    """While a task runs, listens for "stop". Uses the offline speech model when there is
    one (nothing leaves the PC); otherwise the same online service Echo is already using
    while it's awake."""

    def __init__(self, recorder, stt, control: TaskControl, listen_seconds: float = 1.5,
                 on_stop=None) -> None:
        self.recorder = recorder
        self.stt = stt
        self.control = control
        self.listen_seconds = listen_seconds
        self.on_stop = on_stop  # e.g. stop speaking at once
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="echo-stop-listener",
                                        daemon=True)
        self._thread.start()

    def join(self, timeout: float = 5.0) -> None:
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def _record(self):
        try:
            return self.recorder.record(max_wait=self.listen_seconds, announce=False)
        except TypeError:  # a recorder without `announce`
            return self.recorder.record(max_wait=self.listen_seconds)

    def check_once(self) -> bool:
        """Listen for one short moment. True if the user said stop."""
        if self.control.asking:
            time.sleep(0.05)
            return False
        with self.control.mic_lock:
            clip = self._record()
        if clip is None:
            return False
        seconds = len(clip.data) / float(clip.sample_rate * clip.sample_width)
        if seconds > 4.0:
            return False  # a long sentence isn't "Echo, stop"
        try:
            text = self.stt.transcribe(clip)
        except Exception as exc:
            log.debug("stop check failed: %s", exc)
            return False
        return is_stop_command(text)

    def _run(self) -> None:
        while self.control.running and not self.control.stopped:
            try:
                if self.check_once():
                    self.control.stop("you said stop")
                    if self.on_stop is not None:
                        self.on_stop()
            except Exception:  # the listener must never take the task down with it
                log.exception("stop listener failed")
                time.sleep(0.5)
