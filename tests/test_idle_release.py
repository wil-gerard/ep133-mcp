"""The server releases the device when idle and reopens it on the next call."""

import time

from ep133_mcp import server


class FakeSession:
    opened = 0

    def open(self):
        FakeSession.opened += 1
        self.closed = False
        return self

    def close(self):
        self.closed = True


def setup(monkeypatch, idle=0.05):
    FakeSession.opened = 0
    monkeypatch.setattr(server, "DeviceSession", FakeSession)
    monkeypatch.setattr(server, "_IDLE_RELEASE_S", idle)
    monkeypatch.setattr(server, "_session", None)


def wait_for(condition, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_idle_session_is_released_and_reopened(monkeypatch):
    setup(monkeypatch)
    first = server._device()
    assert wait_for(lambda: server._session is None) and first.closed
    second = server._device()
    assert second is not first and FakeSession.opened == 2
    server._session = None


def test_running_operation_keeps_the_device(monkeypatch):
    setup(monkeypatch)
    with server._operation_lock:
        session = server._device()
        time.sleep(0.2)                                   # several idle periods inside one operation
        assert server._session is session and not session.closed
    assert wait_for(lambda: server._session is None)


def test_audition_keeps_the_device(monkeypatch):
    setup(monkeypatch)
    monkeypatch.setattr(server._playback, "running", lambda: True)
    session = server._device()
    time.sleep(0.2)
    assert server._session is session and not session.closed
    monkeypatch.setattr(server._playback, "running", lambda: False)
    assert wait_for(lambda: server._session is None)


def test_zero_keeps_the_device_open(monkeypatch):
    setup(monkeypatch, idle=0)
    session = server._device()
    time.sleep(0.1)
    assert server._session is session and not session.closed
    server._session = None
