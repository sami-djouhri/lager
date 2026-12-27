"""Papierkorb des Lagers (seit 2026-11-21): gleiche Nummer, Folgewirkungen zurueck."""

from datetime import datetime, timedelta, timezone

from app import papierkorb_mechanik as korb
from app.models import Papierkorb


def _platz(client, name="Keller", art="raum"):
    r = client.post("/api/plaetze", json={"name": name, "art": art})
    assert r.status_code == 201, r.text
    return r.json()


def _korb(client):
    return client.get("/api/papierkorb").json()


def _zurueck(client, art, alte_id):
    e = next(k for k in _korb(client) if k["art"] == art and k["alte_id"] == str(alte_id))
    r = client.post(f"/api/papierkorb/{e['id']}/wiederherstellen")
    assert r.status_code == 200, r.text
    return r.json()


def test_sache_kommt_mit_nummer_und_kennung_zurueck(client):
    s = client.post("/api/electronics", json={"name": "Fernseher"}).json()
    assert client.delete(f"/api/electronics/{s['id']}").status_code == 204
    assert _zurueck(client, "sache", s["id"])["id"] == s["id"]
    zurueck = client.get(f"/api/electronics/{s['id']}").json()
    assert zurueck["kennung"] == s["kennung"]
    assert zurueck["name"] == "Fernseher"


def test_sache_ohne_platz_geht_auf_den_shopfloor(client, db_session):
    platz = _platz(client)
    s = client.post("/api/electronics", json={"name": "Lampe", "platz_id": platz["id"]}).json()
    client.delete(f"/api/electronics/{s['id']}")
    client.delete(f"/api/plaetze/{platz['id']}")
    # Den Platz endgueltig weg, dann die Sache zurueck: ohne Platz statt tote Nummer
    e = next(k for k in _korb(client) if k["art"] == "platz")
    client.delete(f"/api/papierkorb/{e['id']}")
    _zurueck(client, "sache", s["id"])
    assert client.get(f"/api/electronics/{s['id']}").json()["platz_id"] is None


def test_produkt_und_posten_kommen_zurueck(client):
    p = client.post("/api/products", json={"name": "Reis", "default_unit": "g"}).json()
    posten = client.post("/api/stock", json={"product_id": p["id"], "quantity": 500, "unit": "g"}).json()
    assert client.delete(f"/api/stock/{posten['id']}").status_code == 204
    assert client.delete(f"/api/products/{p['id']}").status_code == 204
    # Posten ohne Produkt kommt nicht zurueck
    e = next(k for k in _korb(client) if k["art"] == "posten")
    assert client.post(f"/api/papierkorb/{e['id']}/wiederherstellen").status_code >= 400
    _zurueck(client, "produkt", p["id"])
    _zurueck(client, "posten", posten["id"])
    assert client.get(f"/api/stock/{posten['id']}").json()["quantity"] == 500


def test_produkt_mit_inzwischen_vergebenem_namen_kommt_nicht_doppelt(client):
    p = client.post("/api/products", json={"name": "Mehl", "default_unit": "g"}).json()
    client.delete(f"/api/products/{p['id']}")
    client.post("/api/products", json={"name": "Mehl", "default_unit": "g"})
    e = next(k for k in _korb(client) if k["art"] == "produkt")
    assert client.post(f"/api/papierkorb/{e['id']}/wiederherstellen").status_code >= 400


def test_bereinigung_nach_30_tagen(client, db_session):
    a = client.post("/api/electronics", json={"name": "Alt"}).json()
    b = client.post("/api/electronics", json={"name": "Neu"}).json()
    client.delete(f"/api/electronics/{a['id']}")
    client.delete(f"/api/electronics/{b['id']}")
    alt = db_session.query(Papierkorb).filter(Papierkorb.alte_id == str(a["id"])).one()
    alt.geloescht_am = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=korb.TAGE + 1)
    db_session.commit()
    assert korb.bereinigen(db_session, Papierkorb) == 1
    db_session.commit()
    assert [k["alte_id"] for k in _korb(client)] == [str(b["id"])]


def test_kontoloeschung_kennt_den_papierkorb():
    from app.konto import PLAN
    assert "papierkorb" in [s.tabelle for s in PLAN.schritte]


def test_neues_bekommt_nicht_die_nummer_aus_dem_papierkorb(client):
    """Befund 2026-12-12: SQLite vergab die Nummer des zuletzt
    geloeschten Postens neu, danach liess er sich nicht mehr zurueckholen."""
    p = client.post("/api/products", json={"name": "Reis", "default_unit": "g"}).json()
    alt = client.post("/api/stock", json={"product_id": p["id"], "quantity": 500, "unit": "g"}).json()
    assert client.delete(f"/api/stock/{alt['id']}").status_code == 204
    neu = client.post("/api/stock", json={"product_id": p["id"], "quantity": 200, "unit": "g"}).json()
    assert neu["id"] != alt["id"]
    assert _zurueck(client, "posten", alt["id"])["id"] == alt["id"]


def test_neues_produkt_nach_geloeschtem_hoechsten(client):
    a = client.post("/api/products", json={"name": "Mehl", "default_unit": "g"}).json()
    assert client.delete(f"/api/products/{a['id']}").status_code in (200, 204)
    b = client.post("/api/products", json={"name": "Zucker", "default_unit": "g"}).json()
    assert b["id"] != a["id"]
    assert _zurueck(client, "produkt", a["id"])["id"] == a["id"]
