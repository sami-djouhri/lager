"""Immer im Haus (Owner 2026-11-27): Essentials verplanen und nachkaufen."""

from datetime import date, timedelta

import pytest

from app.services.immer_im_haus import ImmerImHaus, vorlauf_tage

HEUTE = date.today()


def _produkt(client, name="Reis", unit="g", minimum=500, **kw) -> int:
    body = {"name": name, "default_unit": unit, "min_stock": minimum, "min_stock_unit": unit, **kw}
    r = client.post("/api/products", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _posten(client, pid, menge, mhd=None, eingang=None, unit="g", **kw) -> dict:
    body = {"product_id": pid, "quantity": menge, "unit": unit,
            "mhd": mhd.isoformat() if mhd else None,
            "purchase_date": eingang.isoformat() if eingang else None, **kw}
    r = client.post("/api/stock", json=body)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.parametrize("haltbarkeit,vorlauf", [
    (730, 60),   # Reis, zwei Jahre: gedeckelt
    (120, 30),   # ein Viertel
    (40, 14),    # Untergrenze
    (5, 14),     # kuerzer als der Vorlauf: der Eingang begrenzt (siehe unten)
    (None, 30),  # kein Eingang, keine Vorgabe
])
def test_vorlauf_ist_ein_viertel_der_haltbarkeit_zwischen_14_und_60(haltbarkeit, vorlauf):
    assert vorlauf_tage(haltbarkeit) == vorlauf


def test_reis_wird_zwei_monate_vor_dem_mhd_faellig(client, db_session):
    pid = _produkt(client)
    mhd = HEUTE + timedelta(days=50)
    _posten(client, pid, 500, mhd=mhd, eingang=mhd - timedelta(days=730))
    _posten(client, pid, 500, mhd=HEUTE + timedelta(days=400), eingang=HEUTE)
    faellig = client.get("/api/vorrat/verplanen").json()
    assert [(f["product_id"], f["mhd"]) for f in faellig] == [(pid, mhd.isoformat())]
    assert faellig[0]["verplanen_ab"] == (mhd - timedelta(days=60)).isoformat()


def test_kurz_haltbares_ist_ab_eingang_faellig_nicht_rueckwirkend(client):
    pid = _produkt(client, "Joghurt", minimum=1)
    mhd = HEUTE + timedelta(days=5)
    _posten(client, pid, 2, mhd=mhd, eingang=HEUTE)
    (f,) = client.get("/api/vorrat/verplanen").json()
    assert f["verplanen_ab"] == HEUTE.isoformat()


def test_ohne_mindestbestand_und_abgelaufenes_wird_nicht_verplant(client):
    ohne = client.post("/api/products", json={"name": "Chips", "default_unit": "g"}).json()["id"]
    _posten(client, ohne, 100, mhd=HEUTE + timedelta(days=3), eingang=HEUTE)
    pid = _produkt(client)
    _posten(client, pid, 500, mhd=HEUTE - timedelta(days=1), eingang=HEUTE - timedelta(days=300))
    assert client.get("/api/vorrat/verplanen").json() == []


def test_vorschau_tage_ziehen_spaeter_faelliges_vor(client):
    pid = _produkt(client)
    mhd = HEUTE + timedelta(days=70)
    _posten(client, pid, 500, mhd=mhd, eingang=mhd - timedelta(days=730))
    assert client.get("/api/vorrat/verplanen").json() == []
    assert len(client.get("/api/vorrat/verplanen", params={"tage": 10}).json()) == 1


def test_uebersicht_nennt_bestand_minimum_und_packungen(client):
    pid = _produkt(client, max_stock=1500)
    _posten(client, pid, 250, mhd=HEUTE + timedelta(days=10), eingang=HEUTE - timedelta(days=300))
    (e,) = client.get("/api/vorrat/immer-im-haus").json()
    assert e["product_id"] == pid and e["bestand"] == 250 and e["unter_minimum"] is True
    assert e["posten"][0]["faellig"] is True


def test_nachkauf_jetzt_unter_minimum_bis_zum_hoechstbestand(client, db_session):
    pid = _produkt(client, max_stock=1500)
    _posten(client, pid, 500, preis=2.0, eingangsmenge=500)  # 0,004 je g
    client.post("/api/stock/consume", json={"product_id": pid, "amount": 300, "unit": "g"})
    n = client.get("/api/vorrat/nachkauf").json()
    (p,) = n["positionen"]
    assert p["jetzt"] is True and p["menge"] == 1300 and p["euro"] == 5.2
    assert n["jetzt_eur"] == 5.2 and n["demnaechst_eur"] == 0


def test_nachkauf_demnaechst_wenn_die_packung_im_zeitraum_ablaeuft(client):
    pid = _produkt(client, "Thunfisch", unit="piece", minimum=1)
    mhd = HEUTE + timedelta(days=20)
    _posten(client, pid, 1, mhd=mhd, eingang=mhd - timedelta(days=700), unit="piece",
            preis=1.5, eingangsmenge=1)
    n = client.get("/api/vorrat/nachkauf", params={"tage": 30}).json()
    (p,) = n["positionen"]
    assert p["jetzt"] is False and p["am"] == mhd.isoformat() and p["menge"] == 1
    assert n["demnaechst_eur"] == 1.5 and n["demnaechst_mit_preis"] == 1
    # Ausserhalb des Zeitraums steht nichts an.
    assert client.get("/api/vorrat/nachkauf", params={"tage": 10}).json()["positionen"] == []


def test_nachkauf_zaehlt_jede_im_zeitraum_ablaufende_packung(client):
    pid = _produkt(client, "Nudeln", minimum=800)
    for tage in (10, 20):
        _posten(client, pid, 500, mhd=HEUTE + timedelta(days=tage), eingang=HEUTE - timedelta(days=300))
    _posten(client, pid, 200, mhd=HEUTE + timedelta(days=300), eingang=HEUTE)
    (p,) = client.get("/api/vorrat/nachkauf").json()["positionen"]
    # Bestand 1200; nach Tag 10 noch 700 (< 800, also faellig ab Tag 10), bis
    # Tag 30 auch die zweite Packung weg: Rest 200, auffuellen um 600, nicht 100.
    assert p["am"] == (HEUTE + timedelta(days=10)).isoformat()
    assert p["menge"] == 600


def test_genug_vorrat_ueber_den_zeitraum_steht_nicht_an(client):
    pid = _produkt(client, "Mehl", minimum=500)
    _posten(client, pid, 500, mhd=HEUTE + timedelta(days=10), eingang=HEUTE - timedelta(days=300))
    _posten(client, pid, 500, mhd=HEUTE + timedelta(days=300), eingang=HEUTE)
    assert client.get("/api/vorrat/nachkauf").json()["positionen"] == []


def test_nachkauf_ohne_preis_ist_keine_null(client):
    pid = _produkt(client, minimum=500)
    _posten(client, pid, 100)
    (p,) = client.get("/api/vorrat/nachkauf").json()["positionen"]
    assert p["euro"] is None


def test_angebrochenes_zaehlt_nicht_fuer_den_nachkauf_wird_aber_verplant(client):
    pid = _produkt(client, minimum=500)
    _posten(client, pid, 500, mhd=HEUTE + timedelta(days=5), eingang=HEUTE - timedelta(days=300))
    assert client.post("/api/stock/anbrechen", json={"product_ids": [pid]}).status_code == 200
    assert client.get("/api/vorrat/nachkauf").json()["positionen"][0]["jetzt"] is True
    assert len(client.get("/api/vorrat/verplanen").json()) == 1


def test_heute_ist_einstellbar(db_session, client):
    pid = _produkt(client)
    mhd = HEUTE + timedelta(days=100)
    _posten(client, pid, 500, mhd=mhd, eingang=mhd - timedelta(days=730))
    assert ImmerImHaus(db_session).verplanen() == []
    assert len(ImmerImHaus(db_session, heute=mhd - timedelta(days=30)).verplanen()) == 1
