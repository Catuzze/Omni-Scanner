"""Disconnessione esplicita, tentativi in attesa ed esiti fuori sessione."""
from threading import Event, Thread

from core.modbus import ModbusEngine
from tests.test_backend_e2e import app, backend, messages, wait_for


def test_disconnect_interrupts_backoff(monkeypatch):
    engine = ModbusEngine()
    engine._last_mode = "tcp"
    engine._last_params = dict(ip="demo", port=1, timeout=1)
    attempts = []
    waiting = Event()
    def fail(*params):
        attempts.append(params)
        waiting.set()
        return False

    monkeypatch.setattr(engine, "connect_tcp", fail)
    thread = Thread(target=engine.reconnect, kwargs={"backoff": 10}, daemon=True)
    thread.start()
    assert waiting.wait(2)
    engine.user_disconnect()
    thread.join(2)
    assert not thread.is_alive()
    assert len(attempts) == 1
    assert not engine.connected


def test_cancelled_worker_cannot_close_a_new_session():
    engine = ModbusEngine()
    engine.connected = True
    engine._last_mode = "tcp"
    assert not engine.reconnect(current=lambda: False)
    assert engine.connected


def test_reconnect_driver_error(backend, monkeypatch):
    def fail(**kwargs):
        raise OSError("driver unavailable")

    backend._set_state("connected")
    monkeypatch.setattr(backend.engine, "reconnect", fail)
    backend.reconnectNow()
    assert wait_for(lambda: not backend.reconnecting)
    assert any("driver unavailable" in m for m in messages(backend, "error"))


def test_late_connection_ignored(backend):
    backend._set_state("connecting")
    previous = backend._session
    backend.disconnectDevice()
    assert wait_for(lambda: backend.connectionState == "disconnected")
    backend._connect_done(previous, True, "", 0)
    backend._reconnect_now_done(previous, True, "")
    assert not backend.connected
    assert not any("Riconnesso" in m for m in messages(backend))
