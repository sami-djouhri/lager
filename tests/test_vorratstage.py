"""Vorratstage (VORRAT_KONZEPT.md, Z1, Entscheid C): Kellerbestand durch den
Tagesverbrauch aus den Kellerentnahmen, kleinster Wert mit Artikel; ohne genug
Verlauf keine Zahl."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from app.models import Verlauf
from tests.test_laeufe import EAN, EAN2, _ein, _kein_openfoodfacts, _keller, _lagern, _produkt  # noqa: F401


def _entnahme_vor_tagen(client, db, code: str, tage: float) -> int:
    """Eine Packung aus dem Keller in die Wohnung (K3), Zeitpunkt zurueckdatiert."""
    erg = _lagern(client, richtung="aus", code=code)
    assert erg["art"] == "gebucht", erg
    pid = erg["ding"]["id"]
    zeile = db.execute(select(Verlauf).where(Verlauf.ziel == "posten", Verlauf.ziel_id == pid,
                                             Verlauf.feld == "platz_id")
                       .order_by(Verlauf.id.desc())).scalars().first()
    zeile.am = datetime.utcnow() - timedelta(days=tage)
    db.commit()
    return pid


def _packungen(client, fach, code: str, n: int) -> None:
    for _ in range(n):
        _ein(client, code=code, platz_id=fach["id"])


def _vt(client, **params):
    r = client.get("/api/stats/vorratstage", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_ohne_entnahmen_keine_zahl(client):
    _keller_raum, fach = _keller(client)
    _produkt(client, min_stock=2, min_stock_unit="piece")
    _packungen(client, fach, EAN, 3)
    v = _vt(client)
    assert v["kleinster"] is None and v["je_artikel"] == []
    assert [z["product_name"] for z in v["ohne_verlauf"]] == ["Joghurt"]
    assert v["ohne_verlauf"][0]["keller_bestand"] == 3


def test_vorratstage_aus_den_kellerentnahmen(client, db_session):
    """Drei Entnahmen ueber zehn Tage: nach der ersten 2 Packungen in 10 Tagen =
    0,2 je Tag; danach liegen noch 4 im Keller = 20 Tage. Die Packung in der
    Wohnung zaehlt nicht zum Kellerbestand."""
    _keller_raum, fach = _keller(client)
    _produkt(client, min_stock=2, min_stock_unit="piece")
    _packungen(client, fach, EAN, 7)
    for tage in (10, 5, 0):
        _entnahme_vor_tagen(client, db_session, EAN, tage)
    v = _vt(client)
    a = v["kleinster"]
    assert a["product_name"] == "Joghurt" and a["entnahmen"] == 3
    assert a["keller_bestand"] == 4 and a["tagesverbrauch"] == 0.2
    assert a["vorratstage"] == 20.0
    assert v["ohne_verlauf"] == []


def test_kleinster_wert_gewinnt(client, db_session):
    _keller_raum, fach = _keller(client)
    _produkt(client, min_stock=1, min_stock_unit="piece")
    _produkt(client, name="Milch", barcode=EAN2, min_stock=1, min_stock_unit="piece")
    _packungen(client, fach, EAN, 7)
    _packungen(client, fach, EAN2, 4)
    for tage in (10, 5, 0):
        _entnahme_vor_tagen(client, db_session, EAN, tage)    # 4 uebrig, 0,2/Tag = 20
        _entnahme_vor_tagen(client, db_session, EAN2, tage)   # 1 uebrig, 0,2/Tag = 5
    v = _vt(client)
    assert v["kleinster"]["product_name"] == "Milch" and v["kleinster"]["vorratstage"] == 5.0
    assert [z["product_name"] for z in v["je_artikel"]] == ["Milch", "Joghurt"]


def test_zurueckgenommene_entnahme_zaehlt_nicht(client, db_session):
    _keller_raum, fach = _keller(client)
    _produkt(client, min_stock=2, min_stock_unit="piece")
    _packungen(client, fach, EAN, 6)
    _entnahme_vor_tagen(client, db_session, EAN, 10)
    _entnahme_vor_tagen(client, db_session, EAN, 5)
    erg = _lagern(client, richtung="aus", code=EAN)
    r = client.post("/api/laeufe/lagern/zuruecknehmen",
                    json={"posten_id": erg["ding"]["id"], "vorher_platz_id": erg["vorher_platz_id"]})
    assert r.status_code == 200, r.text
    v = _vt(client)
    assert v["kleinster"] is None
    assert v["ohne_verlauf"][0]["entnahmen"] == 2 and v["ohne_verlauf"][0]["keller_bestand"] == 4


def test_zu_kurze_spanne_ist_kein_verlauf(client, db_session):
    _keller_raum, fach = _keller(client)
    _produkt(client, min_stock=2, min_stock_unit="piece")
    _packungen(client, fach, EAN, 5)
    for tage in (3, 2, 1):
        _entnahme_vor_tagen(client, db_session, EAN, tage)
    v = _vt(client)
    assert v["kleinster"] is None and v["ohne_verlauf"][0]["entnahmen"] == 3


def test_nur_essentials_und_nur_die_vergleichseinheit(client, db_session):
    """Ohne Mindestbestand kein Essential; Bestand in anderer Einheit zaehlt nicht."""
    _keller_raum, fach = _keller(client)
    _produkt(client)  # kein min_stock
    _produkt(client, name="Reis", barcode=EAN2, default_unit="g", min_stock=500,
             min_stock_unit="g", typical_pack_sizes=[1000])
    _packungen(client, fach, EAN, 2)
    _packungen(client, fach, EAN2, 2)
    v = _vt(client)
    assert [z["product_name"] for z in v["ohne_verlauf"]] == ["Reis"]
    assert v["ohne_verlauf"][0]["keller_bestand"] == 2000 and v["ohne_verlauf"][0]["unit"] == "g"
