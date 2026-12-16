"""BACnet 7.0-beta4: Esplora, l'albero della rete con i valori dal vivo.

Reti > dispositivi > gruppi per tipo > oggetti, in un elenco piatto che si
apre e si chiude senza tornare in cima (ListModel.sync), ogni dispositivo
letto per conto suo, la ricerca su tutta la rete, il dettaglio dell'oggetto
con l'array delle priorita' e i valori che arrivano dal monitor COV.
Tutto contro la rete virtuale della Demo.
"""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.bacnet_sim import DEMO_ALL  # noqa: E402


def wait_for(condition, timeout=8.0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    QCoreApplication.processEvents()
    return condition()


# ------------------------------------------------------------------ ListModel.sync (senza rete)
def test_sync_cambia_solo_il_pezzo_di_mezzo():
    from frontend.models import ListModel
    model = ListModel(("id", "label"))
    events = []
    model.rowsInserted.connect(lambda parent, first, last: events.append(("ins", first, last)))
    model.rowsRemoved.connect(lambda parent, first, last: events.append(("rem", first, last)))
    model.modelReset.connect(lambda: events.append(("reset",)))
    model.dataChanged.connect(lambda a, b, roles=None: events.append(("chg", a.row(), b.row())))
    rows = [{"id": n, "label": n} for n in "abcde"]
    model.sync(rows)
    assert model.count == 5 and events == [("ins", 0, 4)]
    events.clear()
    # si apre un nodo: tre righe nuove dopo la b, le altre restano
    model.sync(rows[:2] + [{"id": f"b{i}", "label": ""} for i in range(3)] + rows[2:])
    assert events == [("ins", 2, 4)] and [r["id"] for r in model.items] == list("ab") + ["b0", "b1", "b2"] + list("cde")
    events.clear()
    # si richiude
    model.sync(rows)
    assert events == [("rem", 2, 4)] and model.count == 5
    events.clear()
    # cambia solo un valore: niente righe tolte o messe
    model.sync(rows[:3] + [{"id": "d", "label": "nuovo"}] + rows[4:])
    assert events == [("chg", 3, 3)]
    events.clear()
    model.sync([])
    assert events == [("rem", 0, 4)] and model.count == 0


def test_valore_corto_nell_albero():
    from frontend.bacnet_backend import BacnetBackend
    short = BacnetBackend._tree_value
    assert short({"type": "analog-input", "value": "21.57687"}) == "21.58"
    assert short({"type": "analog-input", "value": "0.93217"}) == "0.932"
    assert short({"type": "analog-input", "value": "50.0"}) == "50.0"            # intero: com'e'
    assert short({"type": "analog-input", "value": "125430.5"}) == "125430.5"
    assert short({"type": "analog-value", "value": "21"}) == "21"
    assert short({"type": "binary-input", "value": "Aperta (active)"}) == "Aperta"
    assert short({"type": "multi-state-value", "value": "Non occupato (2)"}) == "Non occupato"
    assert short({"type": "trend-log", "value": "361 record"}) == "361 record"
    assert short({"type": "analog-input", "value": "nan"}) == "nan"


# ------------------------------------------------------------------ con la Demo
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_bacnet_esplora")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def demo(app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    backend = Backend()
    b = backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    assert wait_for(lambda: b.running)
    b.discover()
    assert wait_for(lambda: not b.discovering and b.devices.count == len(DEMO_ALL))
    assert wait_for(lambda: b.explorer.count > 0)
    yield backend, b
    backend.shutdown()
    QCoreApplication.processEvents()


def rows(b):
    return {r["id"]: r for r in b.explorer.items}


def ids(b):
    return [r["id"] for r in b.explorer.items]


def test_albero_reti_e_dispositivi(demo):
    backend, b = demo
    tree = rows(b)
    # la rete locale e la rete 2001 dietro il router, con i loro dispositivi
    assert ids(b)[0] == "net:local" and tree["net:local"]["label"] == "Rete della Demo"
    assert tree["net:2001"]["label"] == "Rete 2001" and tree["net:2001"]["value"] == "2 dispositivi"
    order = ids(b)
    assert order.index("dev:5001") > order.index("net:2001") > order.index("dev:9001")
    assert tree["dev:1001"]["label"] == "Regolatore ufficio 1" and tree["dev:1001"]["sub"] == "1001"
    assert tree["dev:1001"]["depth"] == 1 and not tree["dev:1001"]["expanded"]
    # la rete si chiude e si riapre
    b.toggleNode("net:2001")
    assert "dev:5001" not in rows(b) and not rows(b)["net:2001"]["expanded"]
    b.toggleNode("net:2001")
    assert "dev:5001" in rows(b)


def test_scegliere_un_dispositivo_lo_apre_con_i_gruppi(demo):
    backend, b = demo
    b.selectNode("dev:1001")
    assert b.selection["kind"] == "device" and b.device == 1001
    assert wait_for(lambda: "grp:1001:ai" in rows(b) and not b.objectsLoading)
    tree = rows(b)
    assert tree["dev:1001"]["expanded"] and tree["dev:1001"]["value"] == "21 oggetti"
    assert tree["grp:1001:ai"]["label"] == "Ingressi analogici" and tree["grp:1001:ai"]["value"] == "3"
    assert tree["grp:1001:trend"]["label"] == "Registri"
    ai1 = tree["obj:1001:analog-input,1"]
    assert ai1["label"] == "Temperatura ambiente" and ai1["sub"] == "AI 1" and ai1["units"] == "°C"
    assert 15 < float(ai1["value"]) and len(ai1["value"].split(".")[-1]) <= 2 and ai1["depth"] == 3
    # nell'albero il valore corto: il testo dello stato, due decimali; intero nell'elenco degli oggetti
    assert tree["obj:1001:binary-input,1"]["value"] in ("Aperta", "Chiusa")
    assert tree["obj:1001:multi-state-value,1"]["value"] == "Comfort"
    full = {r["short"]: r["value"] for r in b.objects.items}
    assert full["BI 1"] in ("Aperta (active)", "Chiusa (inactive)") and full["MSV 1"] == "Comfort (2)"
    # il device stesso non e' fra gli oggetti: e' il nodo del dispositivo
    assert "obj:1001:device,1001" not in tree
    # la CO2 della Demo e' sopra il limite: allarme sull'oggetto, sul gruppo e sul dispositivo
    assert wait_for(lambda: rows(b)["obj:1001:analog-input,3"]["tone"] == "alarm", 10)
    assert rows(b)["grp:1001:ai"]["alarms"] >= 1 and rows(b)["dev:1001"]["alarms"] >= 1
    # un gruppo scelto filtra l'elenco degli oggetti del dettaglio
    b.selectNode("grp:1001:ai")
    assert b.selection["groupLabel"] == "Ingressi analogici" and b.objectsGroup == "ai"
    assert [r["short"] for r in b.objects.items] == ["AI 1", "AI 2", "AI 3"]
    b.selectNode("dev:1001")
    assert b.objectsGroup == "" and b.objects.count == 22


def test_piu_dispositivi_aperti_insieme(demo):
    backend, b = demo
    b.setNodeOpen("dev:2001", True)
    b.setNodeOpen("dev:3001", True)
    assert rows(b)["msg:2001"]["busy"]                  # in lettura, senza cambiare il dispositivo aperto
    assert b.device == -1
    assert wait_for(lambda: "grp:2001:ai" in rows(b) and "grp:3001:ai" in rows(b))
    assert "obj:3001:trend-log-multiple,1" in rows(b)
    # chiudere un dispositivo toglie solo le sue righe
    before = ids(b)
    b.toggleNode("dev:2001")
    after = ids(b)
    assert "grp:2001:ai" not in after and after[0] == before[0] and "grp:3001:ai" in after
    # tutti chiusi, poi tutti aperti (solo quelli gia' letti)
    b.expandAll(False)
    assert not any(r["kind"] == "group" for r in b.explorer.items)
    b.expandAll(True)
    assert "grp:2001:ai" in rows(b) and "grp:3001:ai" in rows(b) and not rows(b)["dev:1002"]["expanded"]


def test_ricerca_su_tutta_la_rete(demo):
    backend, b = demo
    b.loadAllObjects()
    assert wait_for(lambda: b.explorerSummary["loaded"] == len(DEMO_ALL), 20)
    assert b.explorerSummary["points"] > 100
    b.expandAll(False)
    b.setField("treeFilter", "setpoint")
    objects = [r for r in b.explorer.items if r["kind"] == "object"]
    assert {(r["device"], r["sub"]) for r in objects} >= {(1001, "AV 1"), (1002, "AV 2"), (5001, "AV 1")}
    assert all("setpoint" in r["label"].lower() for r in objects)
    assert "dev:3001" not in rows(b)                     # il contatore non ha setpoint
    b.setField("treeFilter", "ai3")                      # tipo e istanza anche senza spazio
    assert {r["sub"] for r in b.explorer.items if r["kind"] == "object"} == {"AI 3"}
    b.setField("treeFilter", "Centrale")                 # un dispositivo per nome: con i suoi oggetti
    assert "dev:2001" in rows(b) and "dev:1001" not in rows(b)
    b.setField("treeFilter", "")
    assert rows(b)["net:local"]["expanded"] and not rows(b)["dev:1001"]["expanded"]


def test_oggetto_con_array_delle_priorita(demo):
    backend, b = demo
    results = []
    b.writeFinished.connect(lambda ok, message: results.append((ok, message)))
    b.revealObject(1001, "analog-value,1")                # dispositivo non ancora letto: arriva da solo
    assert wait_for(lambda: b.selectedNode == "obj:1001:analog-value,1" and not b.propertiesLoading
                    and b.properties.count > 0, 10)
    assert b.selection == {"kind": "object", "device": 1001, "key": "analog-value,1", "group": "",
                           "groupLabel": "", "groupIcon": "", "network": ""}
    assert rows(b)["grp:1001:av"]["expanded"] and b.selectedRow == ids(b).index("obj:1001:analog-value,1")
    detail = b.objectDetail
    assert detail["priorities"] == [""] * 16 and detail["active"] == 0 and detail["relinquish"] == "21"
    b.write("analog-value,1", "present-value", "23.5", "8")
    assert wait_for(lambda: results and b.objectDetail.get("active") == 8 and not b.propertiesLoading, 10)
    assert results[0][0] and b.objectDetail["priorities"][7] == "23.5" and b.objectDetail["present"] == "23.5"
    assert wait_for(lambda: rows(b)["obj:1001:analog-value,1"]["value"] == "23.5")
    b.release("analog-value,1", "8")
    assert wait_for(lambda: len(results) == 2 and b.objectDetail.get("active") == 0 and not b.propertiesLoading, 10)
    assert wait_for(lambda: rows(b)["obj:1001:analog-value,1"]["value"] == "21")
    # binari e multistato: i testi degli stati per il pannello del valore
    b.selectNode("obj:1001:multi-state-value,1")
    assert wait_for(lambda: not b.propertiesLoading and b.properties.count > 0)
    assert b.objectDetail["states"] == ["Spento", "Comfort", "Economy", "Antigelo"]
    b.selectNode("obj:1001:binary-value,1")
    assert wait_for(lambda: not b.propertiesLoading and b.properties.count > 0)
    assert b.objectDetail["states"] == ["Libero", "Occupato"]


def test_valori_dal_monitor_cov_e_aggiornamento_automatico(demo):
    backend, b = demo
    b.selectNode("dev:3001")
    assert wait_for(lambda: "obj:3001:analog-input,1" in rows(b) and not b.objectsLoading)
    first = rows(b)["obj:3001:analog-input,1"]["value"]
    b.watch("analog-input,1")
    assert wait_for(lambda: rows(b)["obj:3001:analog-input,1"]["value"] != first, 12)
    b.clearCov()
    # aggiornamento automatico: i valori si rileggono da soli, senza "Rilettura" in testata
    b.setField("autoRefresh", "1")
    stamp = b._values_at[3001]
    assert wait_for(lambda: b._values_at[3001] > stamp, 6)
    assert not b.objectsLoading
    b.setField("autoRefresh", "0")


def test_rete_scelta_e_dispositivo_tolto(demo):
    backend, b = demo
    b.selectNode("net:2001")
    assert b.selection["kind"] == "network" and b.selection["network"] == "2001"
    assert [d["instance"] for d in b.networkDevices.items] == [5001, 5002]
    b.selectNode("net:local")
    assert 1001 in [d["instance"] for d in b.networkDevices.items] and b.networkDevices.count == 6
    b.selectNode("dev:4001")
    assert wait_for(lambda: not b.objectsLoading and b.objects.count > 40 and "grp:4001:bo" in rows(b))
    tree = rows(b)
    assert not tree["grp:4001:bo"]["expanded"]            # 48 oggetti: i gruppi nascono chiusi
    b.forgetDevice(4001)
    assert "dev:4001" not in rows(b) and b.device == -1 and b.selectedNode == ""
    assert b.devices.count == len(DEMO_ALL) - 1


def test_fermo_si_vede_ancora_quello_letto(demo):
    backend, b = demo
    b.selectNode("dev:1001")
    assert wait_for(lambda: "grp:1001:ai" in rows(b) and not b.objectsLoading)
    b.stop()
    assert wait_for(lambda: not b.running and b.state == "stopped")
    b.selectNode("obj:1001:analog-input,1")               # senza rete: il dettaglio usa i valori letti
    assert b.objectKey == "analog-input,1" and b.objectInfo["name"] == "Temperatura ambiente"
    assert "grp:1001:ai" in rows(b)
