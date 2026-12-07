"""Postausgang der Lager-App: Buchungen aus dem Keller genau einmal (Owner 2026-11-11).

Jeder Test haelt eine Zusage fest: ein zweites Senden bucht nie doppelt, eine
Rueckfrage wartet auf „Klaeren“ statt geraten zu werden, ein Ausfall von medien
blockiert den Postausgang nicht dauerhaft, und ein Abschluss wartet auf seinen Lauf.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.models import Schritt
from app.services import medien

EAN = "4006381333627"


@pytest.fixture(autouse=True)
def _kein_openfoodfacts():
    with patch("app.api.routes_laeufe.BarcodeService.lookup", new=AsyncMock(return_value=None)):
        yield


def _senden(client, schluessel, art, **anfrage):
    if art == "einbuchen":
        anfrage.setdefault("bereich", "lebensmittel")
    r = client.post("/api/schritte", json={"schluessel": schluessel, "art": art, "anfrage": anfrage,
                                           "gescannt_am": "2026-11-11T19:00:00Z"})
    assert r.status_code == 200, r.text
    return r.json()


def _produkt(client):
    r = client.post("/api/products", json={"name": "Joghurt", "barcode": EAN, "default_unit": "piece",
                                           "typical_pack_sizes": [1], "shelf_life_days_default": 10})
    assert r.status_code == 201, r.text


def _platz(client, name):
    r = client.post("/api/plaetze", json={"name": name, "art": "raum"})
    assert r.status_code == 201, r.text
    return r.json()


def _menge(client):
    return [p["quantity"] for p in client.get("/api/stock", params={"bereich": "lebensmittel"}).json()["items"]]


def test_zweites_senden_bucht_nicht_doppelt(client):
    """Die Verbindung reisst nach dem Commit: die App sendet denselben Schritt erneut."""
    _produkt(client)
    a = _senden(client, "schritt-0001", "einbuchen", code=EAN)
    b = _senden(client, "schritt-0001", "einbuchen", code=EAN)
    assert a["status"] == b["status"] == "erledigt"
    assert a["antwort"]["posten"]["id"] == b["antwort"]["posten"]["id"]
    assert _menge(client) == [1]


def test_lauf_schritte_legen_gleiches_mhd_zusammen(client):
    """Owner: ein Posten je MHD, auch wenn die Posten-Nummer im Keller noch unbekannt war."""
    _produkt(client)
    _senden(client, "schritt-0001", "einbuchen", code=EAN)
    b = _senden(client, "schritt-0002", "einbuchen", code=EAN, lauf_schritte=["schritt-0001"])
    assert b["antwort"]["art"] == "mehr"
    assert _menge(client) == [2]


def test_rueckfrage_wartet_auf_klaeren_und_wird_beantwortet(client):
    a = _senden(client, "schritt-0001", "einbuchen", code=EAN)
    assert a["status"] == "klaeren" and a["antwort"]["art"] == "name_fehlt"
    assert [s["schluessel"] for s in client.get("/api/schritte").json()] == ["schritt-0001"]

    r = client.post("/api/schritte/schritt-0001/antwort", json={"felder": {"name": "Haferdrink"}})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "erledigt" and r.json()["antwort"]["art"] == "neu"
    assert client.get("/api/schritte").json() == []
    # Ein zweites Beantworten bucht nicht noch einmal.
    assert client.post("/api/schritte/schritt-0001/antwort",
                       json={"felder": {"name": "Haferdrink"}}).status_code == 422
    assert _menge(client) == [1]


def test_antwort_nimmt_nur_felder_der_rueckfrage(client):
    _senden(client, "schritt-0001", "einbuchen", code=EAN)
    r = client.post("/api/schritte/schritt-0001/antwort", json={"felder": {"bereich": "technik"}})
    assert r.status_code == 422
    assert client.get("/api/schritte/schritt-0001").json()["status"] == "klaeren"


def test_fachliche_ablehnung_wird_gespeichert_statt_zu_blockieren(client):
    a = _senden(client, "schritt-0001", "einbuchen", code="L-001")
    assert a["status"] == "fehler" and "Platz-Etikett" in a["meldung"]
    # Erneut gesendet: dieselbe Antwort, kein zweiter Versuch.
    assert _senden(client, "schritt-0001", "einbuchen", code="L-001")["status"] == "fehler"
    v = client.post("/api/schritte/schritt-0001/verwerfen")
    assert v.status_code == 200 and v.json()["status"] == "verworfen"


def test_medien_weg_heisst_spaeter_erneut(client):
    """Ein Ausfall von medien ist kein Fehler des Schritts: nichts gespeichert, 503."""
    weg = medien.NichtErreichbar("medien ist gerade nicht erreichbar.", {})
    with patch("app.api.routes_schritte.einbuchen_ausfuehren", new=AsyncMock(side_effect=weg)):
        r = client.post("/api/schritte", json={"schluessel": "schritt-0001", "art": "einbuchen",
                                               "anfrage": {"bereich": "lebensmittel", "code": EAN}})
    assert r.status_code == 503 and r.json()["details"]["spaeter"] is True
    assert client.get("/api/schritte/schritt-0001").status_code == 422
    _produkt(client)
    assert _senden(client, "schritt-0001", "einbuchen", code=EAN)["status"] == "erledigt"


def test_abschluss_wartet_bis_der_lauf_entschieden_ist(client):
    _produkt(client)
    _senden(client, "schritt-0001", "einbuchen", code=EAN)
    _senden(client, "schritt-0002", "einbuchen", name="")  # ohne Code und Name: Rueckfrage
    zwei = client.get("/api/schritte/schritt-0002").json()
    assert zwei["status"] == "klaeren"
    ab = _senden(client, "schritt-0003", "abschluss", bereich="lebensmittel",
                 schritte=["schritt-0001", "schritt-0002", "nie-gesendet-1"], gesamt=12.5, laden="Kaufland")
    assert ab["status"] == "wartet"

    r = client.post("/api/schritte/schritt-0002/antwort", json={"felder": {"name": "Brot"}})
    assert r.json()["status"] == "erledigt"
    ab = client.get("/api/schritte/schritt-0003").json()
    assert ab["status"] == "erledigt"
    assert ab["antwort"]["posten"] == 2 and ab["antwort"]["gesamt"] == 12.5
    einkauf = ab["antwort"]["id"]
    for p in client.get("/api/stock", params={"bereich": "lebensmittel"}).json()["items"]:
        assert client.get(f"/api/stock/{p['id']}").json()["einkauf_id"] == einkauf


def test_abschluss_ohne_gebuchtes_ist_erledigt_ohne_einkauf(client):
    _senden(client, "schritt-0001", "einbuchen", code=EAN)
    client.post("/api/schritte/schritt-0001/verwerfen")
    ab = _senden(client, "schritt-0002", "abschluss", bereich="lebensmittel",
                 schritte=["schritt-0001"], gesamt=3)
    assert ab["status"] == "erledigt" and ab["antwort"] is None
    assert client.get("/api/einkaeufe").json() == []


def test_verworfener_scan_laesst_wartenden_abschluss_buchen(client):
    _produkt(client)
    _senden(client, "schritt-0001", "einbuchen", code=EAN)
    _senden(client, "schritt-0002", "einbuchen", code="4000521003753")  # unbekannt: Rueckfrage
    _senden(client, "schritt-0003", "abschluss", bereich="lebensmittel",
            schritte=["schritt-0001", "schritt-0002"], gesamt=2)
    client.post("/api/schritte/schritt-0002/verwerfen")
    ab = client.get("/api/schritte/schritt-0003").json()
    assert ab["status"] == "erledigt" and ab["antwort"]["posten"] == 1


def test_lagern_rueckfrage_welches_mhd(client):
    keller = _platz(client, "Keller")
    _produkt(client)
    bald = (date.today() + timedelta(days=4)).isoformat()
    spaet = (date.today() + timedelta(days=11)).isoformat()
    client.post("/api/laeufe/einbuchen", json={"bereich": "lebensmittel", "code": EAN, "mhd": bald})
    client.post("/api/laeufe/einbuchen", json={"bereich": "lebensmittel", "code": EAN, "mhd": spaet})
    a = _senden(client, "schritt-0001", "lagern", richtung="ein", code=EAN, platz_id=keller["id"])
    assert a["status"] == "klaeren" and a["antwort"]["mhds"] == [bald, spaet]
    r = client.post("/api/schritte/schritt-0001/antwort", json={"felder": {"mhd": spaet}})
    assert r.json()["status"] == "erledigt" and r.json()["antwort"]["ding"]["platz_id"] == keller["id"]


def test_unbekannter_code_beim_lagern_ist_ein_fehler_mit_hinweis(client):
    a = _senden(client, "schritt-0001", "lagern", richtung="aus", code=EAN)
    assert a["status"] == "fehler" and "Erst einbuchen" in a["meldung"]


def test_erledigtes_laesst_sich_nicht_verwerfen(client):
    _produkt(client)
    _senden(client, "schritt-0001", "einbuchen", code=EAN)
    assert client.post("/api/schritte/schritt-0001/verwerfen").status_code == 422


def test_haengender_schritt_wird_als_unklar_gemeldet(client, db_session):
    """Stirbt der Dienst waehrend der Buchung, weiss niemand, ob gebucht wurde: nachsehen lassen."""
    db_session.add(Schritt(schluessel="schritt-0001", art="einbuchen", status="laeuft",
                           anfrage_json="{}", owner_sub="",
                           geaendert_am=datetime.now(timezone.utc) - timedelta(minutes=5)))
    db_session.commit()
    a = _senden(client, "schritt-0001", "einbuchen", code=EAN)
    assert a["status"] == "fehler" and "nachsehen" in a["meldung"]
    assert _menge(client) == []


def test_ungueltige_art_und_kennung(client):
    r = client.post("/api/schritte", json={"schluessel": "schritt-0001", "art": "loeschen", "anfrage": {}})
    assert r.status_code == 422
    r = client.post("/api/schritte", json={"schluessel": "kurz", "art": "einbuchen", "anfrage": {}})
    assert r.status_code == 422
