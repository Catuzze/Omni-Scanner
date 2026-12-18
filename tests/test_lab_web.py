"""Prove del pannello web del Lab: banco vero con orologio finto e server su porta libera."""
import http.client
import json

import pytest

from omni_lab.__main__ import build
from omni_lab.clock import FakeClock
from omni_lab.web import PanelServer

H = {"Content-Type": "application/json", "X-Omni-Lab": "1"}


@pytest.fixture()
def env():
    clock = FakeClock()
    bench = build(clock=clock)
    panel = PanelServer(bench, "127.0.0.1", 0)
    panel.start()
    yield bench, panel, clock
    panel.stop()


def call(panel, method, path, body=None, headers=None, raw=None, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", panel.port, timeout=5)
    try:
        hdrs = dict(headers or {})
        data = raw if raw is not None else (None if body is None else json.dumps(body))
        conn.putrequest(method, path, skip_host=host is not None)
        if host is not None:
            conn.putheader("Host", host)
        for k, v in hdrs.items():
            conn.putheader(k, v)
        if data is not None:
            data = data.encode() if isinstance(data, str) else data
            conn.putheader("Content-Length", str(len(data)))
        conn.endheaders(data)
        resp = conn.getresponse()
        payload = resp.read()
        return resp.status, dict(resp.getheaders()), payload
    finally:
        conn.close()


def post(panel, path, body, **kw):
    status, hdr, payload = call(panel, "POST", path, body, kw.pop("headers", H), **kw)
    return status, hdr, (json.loads(payload) if payload and hdr.get("Content-Type", "").startswith("application/json") else payload)


def state(panel):
    return json.loads(call(panel, "GET", "/api/state")[2])


def dev(st, unit):
    return next(d for d in st["devices"] if d["unit_id"] == unit)


def point(d, key):
    return next(p for p in d["points"] if p["key"] == key)


def test_health_e_intestazioni(env):
    _, panel, _ = env
    status, hdr, body = call(panel, "GET", "/api/health")
    assert status == 200 and json.loads(body) == {"ok": True}
    assert hdr["Cache-Control"] == "no-store"
    assert hdr["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'self'" in hdr["Content-Security-Policy"]
    assert hdr["Referrer-Policy"] == "no-referrer"
    assert not any(k.lower().startswith("access-control-") for k in hdr)


def test_state_e_pagina_statica(env):
    _, panel, _ = env
    st = state(panel)
    assert [d["unit_id"] for d in st["devices"]] == [1, 2]
    assert st["bench"]["modbus"]["port"] == 5020
    status, hdr, body = call(panel, "GET", "/")
    assert status == 200 and hdr["Content-Type"].startswith("text/html") and b"app.js" in body
    assert call(panel, "GET", "/static/app.css")[0] == 200
    assert call(panel, "GET", "/static/fonts/Poppins-Regular.ttf")[0] == 200


def test_set_point_valido_e_rifiutato(env):
    bench, panel, _ = env
    assert post(panel, "/api/devices/1/points/speed_sp", {"value": 750})[0] == 200
    assert point(dev(state(panel), 1), "speed_sp")["value"] == 750
    before = state(panel)
    status, _, body = post(panel, "/api/devices/1/points/speed_sp", {"value": 1001})
    assert status == 400 and body["error"] == "illegal_value" and body["message"]
    assert point(dev(state(panel), 1), "speed_sp")["value"] == 750
    assert dev(state(panel), 1)["phase"] == dev(before, 1)["phase"]
    # tipo sbagliato, punto sconosciuto, dispositivo sconosciuto
    assert post(panel, "/api/devices/1/points/speed_sp", {"value": "7"})[0] == 400
    assert post(panel, "/api/devices/1/points/speed_sp", {"value": True})[0] == 400
    assert post(panel, "/api/devices/1/points/speed_sp", {})[0] == 400
    assert post(panel, "/api/devices/1/points/non_c_e", {"value": 1})[0] == 404
    assert post(panel, "/api/devices/9/points/speed_sp", {"value": 1})[0] == 404
    assert post(panel, "/api/devices/1/points/run_fb", {"value": 1})[0] == 400  # sola lettura


def test_marcia_e_avvio(env):
    _, panel, clock = env
    assert post(panel, "/api/devices/1/points/run_cmd", {"value": 1})[0] == 200
    d = dev(state(panel), 1)
    assert d["phase"] == "starting" and d["pending_s"] > 0
    clock.advance(5)
    d = dev(state(panel), 1)
    assert d["phase"] == "running" and point(d, "run_fb")["value"] == 1


def test_force_unforce(env):
    _, panel, _ = env
    assert post(panel, "/api/devices/1/force/run_fb", {"value": 1})[0] == 200
    d = dev(state(panel), 1)
    assert d["forced"] == ["run_fb"] and point(d, "run_fb")["value"] == 1 and point(d, "run_fb")["model"] == 0
    assert post(panel, "/api/devices/1/force/run_fb", {"value": None})[0] == 200
    assert dev(state(panel), 1)["forced"] == []
    assert post(panel, "/api/devices/1/force/run_cmd", {"value": 1})[0] == 400  # un comando non si forza
    assert post(panel, "/api/devices/1/force/run_fb", {})[0] == 400


def test_faults_online_reset(env):
    _, panel, clock = env
    assert post(panel, "/api/devices/2/faults/fail_to_start", {"armed": True})[0] == 200
    assert dev(state(panel), 2)["faults"][0]["armed"] is True
    assert post(panel, "/api/devices/2/faults/nessuno", {"armed": True})[0] == 404
    assert post(panel, "/api/devices/2/faults/fail_to_start", {"armed": "si"})[0] == 400
    post(panel, "/api/devices/2/points/run_cmd", {"value": 1})
    clock.advance(5)
    assert dev(state(panel), 2)["phase"] == "failed" and dev(state(panel), 2)["latched_fault"]
    assert post(panel, "/api/devices/2/online", {"online": False})[0] == 200
    assert dev(state(panel), 2)["online"] is False
    assert post(panel, "/api/devices/2/online", {"online": 0})[0] == 400
    # reset del singolo: l'altro non cambia
    post(panel, "/api/devices/1/points/run_cmd", {"value": 1})
    assert post(panel, "/api/devices/2/reset", {})[0] == 200
    s = state(panel)
    assert dev(s, 2)["phase"] == "stopped" and dev(s, 2)["online"] is True and not dev(s, 2)["latched_fault"]
    assert dev(s, 1)["phase"] != "stopped"
    assert post(panel, "/api/reset", {})[0] == 200
    assert dev(state(panel), 1)["phase"] == "stopped"


def test_eventi_ed_export(env):
    _, panel, _ = env
    post(panel, "/api/devices/1/points/speed_sp", {"value": 300})
    status, _, body = call(panel, "GET", "/api/events?after=0")
    events = json.loads(body)
    assert status == 200 and events and events[-1]["source"] == "panel"
    last = events[-1]["seq"]
    assert json.loads(call(panel, "GET", f"/api/events?after={last}")[2]) == []
    assert call(panel, "GET", "/api/events?after=x")[0] == 400
    status, hdr, body = call(panel, "GET", "/api/bench/export")
    assert status == 200 and "attachment" in hdr["Content-Disposition"]
    assert json.loads(body)["schema"] == "omni-lab/bench@1"


def test_rotte_sconosciute_e_metodi(env):
    _, panel, _ = env
    assert call(panel, "GET", "/api/non-esiste")[0] == 404
    assert call(panel, "GET", "/nulla")[0] == 404
    assert post(panel, "/api/non-esiste", {})[0] == 404
    assert call(panel, "PUT", "/api/state", headers=H, raw="{}")[0] == 405
    status, hdr, _ = call(panel, "OPTIONS", "/api/state", headers={"Origin": "http://evil.example"})
    assert status == 405 and "Access-Control-Allow-Origin" not in hdr


def test_post_senza_intestazioni_giuste(env):
    bench, panel, _ = env
    # senza X-Omni-Lab
    assert call(panel, "POST", "/api/reset", raw="{}", headers={"Content-Type": "application/json"})[0] == 403
    # tipo di contenuto sbagliato
    assert call(panel, "POST", "/api/reset", raw="{}", headers={"Content-Type": "text/plain", "X-Omni-Lab": "1"})[0] == 415
    assert call(panel, "POST", "/api/reset", raw="{}",
                headers={"Content-Type": "application/x-www-form-urlencoded", "X-Omni-Lab": "1"})[0] == 415
    # origine estranea
    assert call(panel, "POST", "/api/reset", raw="{}", headers=dict(H, Origin="http://evil.example"))[0] == 403
    # JSON non valido o non oggetto
    assert call(panel, "POST", "/api/reset", raw="{non json", headers=H)[0] == 400
    assert call(panel, "POST", "/api/reset", raw="[1]", headers=H)[0] == 400
    # lo stato non e' cambiato dai rifiuti
    assert state(panel)["session"]["last_seq"] == 0


def test_host_estraneo_rifiutato(env):
    _, panel, _ = env
    assert call(panel, "GET", "/api/state", host="evil.example")[0] == 403
    assert call(panel, "GET", "/api/state", host=f"evil.example:{panel.port}")[0] == 403
    assert call(panel, "GET", "/", host="127.0.0.1.evil.example")[0] == 403
    assert call(panel, "POST", "/api/reset", raw="{}", headers=H, host="evil.example")[0] == 403
    for ok in ("localhost", f"localhost:{panel.port}", "127.0.0.1", f"127.0.0.1:{panel.port}", "LOCALHOST:80"):
        assert call(panel, "GET", "/api/health", host=ok)[0] == 200


def test_corpo_troppo_grande(env):
    _, panel, _ = env
    big = json.dumps({"value": 1, "x": "a" * 5000})
    status, _, body = call(panel, "POST", "/api/devices/1/points/speed_sp", raw=big, headers=H)
    assert status == 413 and json.loads(body)["error"] == "payload_too_large"


@pytest.mark.parametrize("path", ["/static/../model.py", "/static/%2e%2e/model.py", "/static/..%2fmodel.py",
                                  "/static/fonts/../../web.py", "/static/..\\model.py", "/static//etc/passwd",
                                  "/static/.hidden"])
def test_percorso_statico_non_esce(env, path):
    _, panel, _ = env
    status, _, body = call(panel, "GET", path)
    assert status in (400, 403, 404)
    assert b"PanelServer" not in body and b"class Bench" not in body


def test_stop_idempotente_e_porta_libera():
    bench = build(clock=FakeClock())
    panel = PanelServer(bench, "127.0.0.1", 0)
    panel.start()
    port = panel.port
    assert port > 0 and call(panel, "GET", "/api/health")[0] == 200
    panel.stop()
    panel.stop()
    again = PanelServer(bench, "127.0.0.1", port)  # la porta si puo' riusare subito
    again.start()
    try:
        assert call(again, "GET", "/api/health")[0] == 200
    finally:
        again.stop()
