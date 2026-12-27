"""Bon bucht ein, Stufe 1 (app/services/bon.py). Alle Bons sind erfunden."""

from datetime import date

from sqlalchemy import select

from app.models import BonKuerzel, Einkauf, Product, StockEntry
from app.services.bon import art_der_zeile

AM = "2026-12-20"


def _bon(zeilen, gesamt=None, zuordnungen=None, kette="lidl", am=AM):
    body = {"kette": kette, "am": am, "zeilen": zeilen}
    if gesamt is not None:
        body["gesamt"] = gesamt
    if zuordnungen:
        body["zuordnungen"] = zuordnungen
    return body


def _produkt(db, name, unit="piece", packung=None, haltbar=None, bereich="lebensmittel"):
    p = Product(name=name, bereich=bereich, default_unit=unit, shelf_life_days_default=haltbar)
    if packung:
        p.typical_pack_sizes = packung
    db.add(p)
    db.commit()
    return p


def test_nebenzeilen_sind_keine_ware():
    assert art_der_zeile("Pfand 0,25", 0.25) == "pfand"
    assert art_der_zeile("LEERGUT", -0.75) == "rabatt"
    assert art_der_zeile("Tragetasche Papier", 0.30) == "tuete"
    assert art_der_zeile("Preisvorteil", -0.40) == "rabatt"
    assert art_der_zeile("Teebeutel Pfefferminz", 1.29) == "ware"
    assert art_der_zeile("Vollmilch", 1.09, art="pfand") == "pfand"


def test_unbekanntes_kuerzel_ist_offen_mit_vorschlag(client, db_session):
    _produkt(db_session, "Vollmilch 3,5 %", unit="ml", packung=[1000])
    r = client.post("/api/bon/pruefen", json=_bon([{"text": "VOLLMILCH 3,5% 1L", "betrag": 1.09}]))
    assert r.status_code == 200
    d = r.json()
    assert d["offen"] == ["vollmilch 3,5% 1l"]
    assert d["zeilen"][0]["stand"] == "offen"
    assert d["zeilen"][0]["vorschlaege"][0]["name"] == "Vollmilch 3,5 %"
    # Pruefen schreibt nichts
    assert db_session.execute(select(StockEntry)).first() is None


def test_buchen_mit_offenem_kuerzel_bucht_nichts(client, db_session):
    r = client.post("/api/bon/buchen", json=_bon([{"text": "VOLLMILCH", "betrag": 1.09}]))
    assert r.status_code == 422
    assert db_session.execute(select(Einkauf)).first() is None


def test_bon_bucht_auf_shopfloor_und_lernt_kuerzel(client, db_session):
    milch = _produkt(db_session, "Vollmilch", unit="ml", packung=[1000], haltbar=10)
    bon = _bon(
        [{"text": "VOLLMILCH 1L", "betrag": 2.18, "anzahl": 2},
         {"text": "Pfand", "betrag": 0.25},
         {"text": "Rabatt Milch", "betrag": -0.20}],
        gesamt=2.23,
        zuordnungen=[{"kuerzel": "Vollmilch  1l", "product_id": milch.id}],
    )
    r = client.post("/api/bon/buchen", json=bon)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["einkauf_id"] and len(d["posten"]) == 1
    p = db_session.get(StockEntry, d["posten"][0])
    assert (p.quantity, p.unit, p.eingangsmenge) == (2000, "ml", 2000)
    assert p.platz_id is None  # Shopfloor
    assert p.preis == 2.18  # Rabatt wird nicht verteilt
    assert p.purchase_date == date(2026, 12, 20)
    assert p.mhd == date(2026, 12, 30)
    e = db_session.get(Einkauf, d["einkauf_id"])
    assert (e.kette, e.laden, e.gesamt, e.bereich) == ("lidl", "Lidl", 2.23, "lebensmittel")

    k = db_session.execute(select(BonKuerzel)).scalar_one()
    assert (k.kette, k.kuerzel, k.menge, k.einheit) == ("lidl", "vollmilch 1l", 1000, "ml")

    # Der naechste Bon kennt das Kuerzel von selbst
    r2 = client.post("/api/bon/pruefen", json=_bon([{"text": "VOLLMILCH 1L", "betrag": 1.09}],
                                                   am="2026-12-21"))
    z = r2.json()["zeilen"][0]
    assert (z["stand"], z["product_id"], z["menge"]) == ("bekannt", milch.id, 1000)
    # ... aber nur bei derselben Kette
    r3 = client.post("/api/bon/pruefen", json=_bon([{"text": "VOLLMILCH 1L", "betrag": 1.09}],
                                                   kette="netto"))
    assert r3.json()["offen"] == ["vollmilch 1l"]


def test_derselbe_bon_bucht_einmal(client, db_session):
    brot = _produkt(db_session, "Brot")
    bon = _bon([{"text": "BROT", "betrag": 2.49}], gesamt=2.49,
               zuordnungen=[{"kuerzel": "BROT", "product_id": brot.id}])
    erst = client.post("/api/bon/buchen", json=bon).json()
    zweit = client.post("/api/bon/buchen", json=bon).json()
    assert zweit["schon_gebucht"] is True
    assert zweit["einkauf_id"] == erst["einkauf_id"]
    assert zweit["posten"] == erst["posten"]
    assert len(db_session.execute(select(StockEntry)).all()) == 1


def test_falsche_summe_bucht_nichts(client, db_session):
    brot = _produkt(db_session, "Brot")
    bon = _bon([{"text": "BROT", "betrag": 2.49}], gesamt=3.49,
               zuordnungen=[{"kuerzel": "BROT", "product_id": brot.id}])
    r = client.post("/api/bon/buchen", json=bon)
    assert r.status_code == 422
    assert db_session.execute(select(StockEntry)).first() is None
    assert db_session.execute(select(BonKuerzel)).first() is None


def test_gramm_ohne_packung_braucht_menge(client, db_session):
    _produkt(db_session, "Hackfleisch", unit="g")
    zeilen = [{"text": "HACK GEM.", "betrag": 3.99}]
    zu = [{"kuerzel": "HACK GEM.", "name": "Hackfleisch"}]
    r = client.post("/api/bon/buchen", json=_bon(zeilen, zuordnungen=zu))
    assert r.status_code == 422
    zu[0].update(menge=500, einheit="g")
    r = client.post("/api/bon/buchen", json=_bon(zeilen, zuordnungen=zu))
    assert r.status_code == 200, r.text
    p = db_session.get(StockEntry, r.json()["posten"][0])
    assert (p.quantity, p.unit, p.preis) == (500, "g", 3.99)


def test_gewogene_ware_ueber_anzahl(client, db_session):
    _produkt(db_session, "Bananen", unit="g")
    bon = _bon([{"text": "BANANEN", "betrag": 1.20, "anzahl": 0.8}],
               zuordnungen=[{"kuerzel": "BANANEN", "name": "Bananen", "menge": 1, "einheit": "kg"}])
    r = client.post("/api/bon/buchen", json=bon)
    p = db_session.get(StockEntry, r.json()["posten"][0])
    assert (p.quantity, p.unit) == (800, "g")


def test_gleiches_kuerzel_wird_ein_posten(client, db_session):
    joghurt = _produkt(db_session, "Joghurt")
    bon = _bon([{"text": "JOGHURT", "betrag": 0.59}, {"text": "BROT", "betrag": 1.0},
                {"text": "JOGHURT", "betrag": 0.59}],
               zuordnungen=[{"kuerzel": "JOGHURT", "product_id": joghurt.id},
                            {"kuerzel": "BROT", "name": "Brot neu"}])
    d = client.post("/api/bon/buchen", json=bon).json()
    assert len(d["posten"]) == 2
    j = db_session.execute(select(StockEntry).where(StockEntry.product_id == joghurt.id)).scalar_one()
    assert (j.quantity, j.preis) == (2, 1.18)
    neu = db_session.execute(select(Product).where(Product.name == "Brot neu")).scalar_one()
    assert neu.bereich == "lebensmittel"


def test_unbekannte_kette_abgelehnt(client):
    r = client.post("/api/bon/pruefen", json=_bon([{"text": "X", "betrag": 1}], kette="aldi"))
    assert r.status_code == 422


def test_kuerzel_vergessen(client, db_session):
    brot = _produkt(db_session, "Brot")
    client.post("/api/bon/buchen", json=_bon([{"text": "BROT", "betrag": 2.49}],
                                             zuordnungen=[{"kuerzel": "BROT", "product_id": brot.id}]))
    liste = client.get("/api/bon/kuerzel").json()
    assert [k["product_name"] for k in liste] == ["Brot"]
    assert client.delete(f"/api/bon/kuerzel/{liste[0]['id']}").status_code == 204
    assert client.get("/api/bon/kuerzel").json() == []


def test_produkt_loeschen_nimmt_kuerzel_mit(client, db_session):
    brot = _produkt(db_session, "Brot")
    db_session.add(BonKuerzel(kette="lidl", kuerzel="brot", product_id=brot.id, menge=1, einheit="piece"))
    db_session.commit()
    assert client.delete(f"/api/products/{brot.id}").status_code in (200, 204)
    assert db_session.execute(select(BonKuerzel)).first() is None
