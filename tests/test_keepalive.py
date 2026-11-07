from __future__ import annotations

import numpy as np

from echo.speech import keepalive as ka


class FakeStream:
    instances: list[FakeStream] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.active = False
        FakeStream.instances.append(self)

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def close(self):
        pass


def test_keepalive_opens_one_silent_stream(monkeypatch):
    FakeStream.instances.clear()
    monkeypatch.setattr(ka.sd, "OutputStream", FakeStream)
    keep = ka.AudioKeepAlive()
    keep.start()
    keep.start()  # idempotent
    assert keep.active and len(FakeStream.instances) == 1

    buf = np.ones((256, 1), dtype=np.float32)
    FakeStream.instances[0].kwargs["callback"](buf, 256, None, None)
    assert not buf.any()  # writes pure silence

    keep.stop()
    assert not keep.active


def test_keepalive_failure_is_not_fatal(monkeypatch):
    def broken(**kwargs):
        raise OSError("no output device")

    monkeypatch.setattr(ka.sd, "OutputStream", broken)
    keep = ka.AudioKeepAlive()
    keep.start()
    assert not keep.active
