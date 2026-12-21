"""Funde der Logik-Durchsicht vom 2026-12-08 (ZIELBILD 112, Welle INTERNAL).

Jeder Test benennt den Fehler, den es vorher gab; ein roter Test hier heisst,
dass der Fehler zurueck ist.
"""

from __future__ import annotations

EAN = "4000000000012"


def _platz(client, name, art="raum", eltern_id=None):
    r = client.post("/api/plaetze", json={"name": name, "art": art, "eltern_id": eltern_id})
    assert r.status_code == 201, r.text
    return r.json()


def _produkt(client, name, einheit="g", **mehr):
    r = client.post("/api/products", json={"name": name, "default_unit": einheit, **mehr})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _posten(client, produkt, menge, platz_id=None, einheit="g"):
    r = client.post("/api/stock", json={"product_id": produkt, "quantity": menge, "unit": einheit,
                                        "platz_id": platz_id})
    assert r.status_code == 201, r.text
    return r.json()


def test_platz_mit_erledigter_inventur_laesst_sich_loeschen(client):
    """Vorher: Inventur.platz_id ohne Cascade, IntegrityError (500)."""
    fach = _platz(client, "Fach L-007")
    mehl = _produkt(client, "Mehl")
    p = _posten(client, mehl, 1000, fach["id"])
    inv = client.post("/api/inventur", json={"platz_id": fach["id"], "stuecke": [], "posten": [{"id": p["id"], "menge": 1000}]})
    assert inv.status_code == 201, inv.text
    assert inv.json()["zustand"] == "erledigt"
    # Fach leeren: Posten ganz ausbuchen
    r = client.post("/api/stock/consume", json={"product_id": mehl, "amount": 1000, "unit": "g"})
    assert r.status_code in (200, 201), r.text
    r = client.delete(f"/api/plaetze/{fach['id']}")
    assert r.status_code in (200, 204), r.text


def test_platz_mit_offener_inventur_wird_abgelehnt(client):
    fach = _platz(client, "Fach L-008")
    mehl = _produkt(client, "Mehl 2")
    p = _posten(client, mehl, 1000, fach["id"])
    inv = client.post("/api/inventur", json={"platz_id": fach["id"], "stuecke": [], "posten": [{"id": p["id"], "menge": 800}]})
    assert inv.status_code == 201, inv.text
    assert inv.json()["zustand"] == "offen"
    client.post("/api/stock/consume", json={"product_id": mehl, "amount": 1000, "unit": "g"})
    r = client.delete(f"/api/plaetze/{fach['id']}")
    assert r.status_code == 422, r.text


def test_inventur_uebernehmen_rechnet_die_differenz_nicht_den_absolutwert(client):
    """Zaehlung 800 bei Soll 1000, danach 300 verbraucht: Uebernehmen ergibt 500, nicht 800."""
    fach = _platz(client, "Fach L-009")
    mehl = _produkt(client, "Mehl 3")
    p = _posten(client, mehl, 1000, fach["id"])
    inv = client.post("/api/inventur", json={"platz_id": fach["id"], "stuecke": [], "posten": [{"id": p["id"], "menge": 800}]}).json()
    nr = [a for a in inv["abweichungen"] if a["art"] == "menge"][0]["nr"]
    r = client.post("/api/stock/consume", json={"product_id": mehl, "amount": 300, "unit": "g"})
    assert r.status_code in (200, 201), r.text
    r = client.post(f"/api/inventur/{inv['id']}/abweichung/{nr}", json={"entscheidung": "uebernehmen"})
    assert r.status_code == 200, r.text
    bestand = client.get(f"/api/stock/{p['id']}").json()
    assert abs(bestand["quantity"] - 500) < 0.01, bestand


def test_einbuchen_mehr_mit_nur_einem_preis_setzt_keinen_halben_preis(client):
    """Vorher: 1. Scan ohne Preis, 2. mit 1.29 -> Eingangsmenge 2, Preis 1.29 = 0,645 je Stueck."""
    _produkt(client, "Joghurt", einheit="piece", barcode=EAN)
    r1 = client.post("/api/laeufe/einbuchen", json={"code": EAN, "bereich": "lebensmittel"})
    assert r1.status_code == 200, r1.text
    r2 = client.post("/api/laeufe/einbuchen", json={"code": EAN, "bereich": "lebensmittel", "preis": 1.29,
                                                     "lauf_posten": [r1.json()["posten"]["id"]]})
    assert r2.json()["art"] == "mehr", r2.json()
    assert r2.status_code == 200, r2.text
    posten = r2.json()["posten"]
    assert posten["eingangsmenge"] == 2
    assert posten["preis"] is None


def test_rezept_vorpruefung_sieht_angebrochenes_nicht_als_verfuegbar(client):
    """Vorher: Vorpruefung zaehlte alles, die Buchung nur Ungeoeffnetes -> irrefuehrende 422."""
    reis = _produkt(client, "Reis")
    p = _posten(client, reis, 500)
    r = client.post("/api/stock/anbrechen", json={"product_ids": [reis]})
    assert r.status_code == 200, r.text
    assert r.json()[0]["ergebnis"] == "angebrochen", r.json()
    r = client.post("/api/stock/consume-recipe", json={
        "ingredients": [{"product_id": reis, "amount": 200, "unit": "g"}], "ref_id": 1})
    assert r.status_code == 422, r.text
    detail = r.json()
    assert "missing" in str(detail) or "fehlen" in str(detail).lower(), detail



def test_lauf_erfindet_kein_gramm_fuer_altposten_ohne_eingangsmenge(client, db_session):
    """Vorher: `eingangsmenge or quantity or 1` buchte „1 g Mehl" bei NULL/0."""
    from app.models import StockEntry
    mehl = _produkt(client, "Mehl", barcode=EAN)
    p = _posten(client, mehl, 500)
    # Altposten: ganz verbraucht, Eingangsmenge unbekannt (Bestand vor 2026-11).
    e = db_session.get(StockEntry, p["id"])
    e.quantity = 0
    e.eingangsmenge = None
    db_session.commit()
    r = client.post("/api/laeufe/einbuchen", json={"bereich": "lebensmittel", "code": EAN})
    assert r.status_code == 200, r.text
    assert r.json()["art"] == "menge_fehlt", r.json()


def test_lauf_nimmt_echte_vorlage_des_letzten_postens(client):
    mehl = _produkt(client, "Mehl", barcode=EAN)
    _posten(client, mehl, 750)
    r = client.post("/api/laeufe/einbuchen", json={"bereich": "lebensmittel", "code": EAN})
    assert r.status_code == 200, r.text
    assert r.json()["art"] == "neu" and r.json()["posten"]["quantity"] == 750


def test_put_stock_haelt_die_schreibsperre(client, monkeypatch):
    """Vorher: quantity absolut ohne begin_immediate (Lost Update gegen Verbrauch)."""
    import app.api.routes_stock as modul
    gesehen = []
    echt = modul.begin_immediate

    def spion(db):
        gesehen.append(True)
        return echt(db)

    monkeypatch.setattr(modul, "begin_immediate", spion)
    mehl = _produkt(client, "Mehl")
    p = _posten(client, mehl, 500)
    r = client.put(f"/api/stock/{p['id']}", json={"quantity": 400, "unit": "g"})
    assert r.status_code == 200, r.text
    assert r.json()["quantity"] == 400
    assert gesehen, "PUT /api/stock lief ohne BEGIN IMMEDIATE"


def test_rezeptbuchung_traegt_quelle_und_bezug_des_rezepts(client, db_session):
    """Vorher: source der ersten Zutat (Vorgabe manual), ref_* nur der ersten Zutat."""
    reis = _produkt(client, "Reis")
    butter = _produkt(client, "Butter")
    _posten(client, reis, 500)
    _posten(client, butter, 200)
    r = client.post("/api/stock/consume-recipe", json={
        "ref_id": 42,
        "ingredients": [
            {"product_id": reis, "amount": 200, "unit": "g"},
            {"product_id": butter, "amount": 50, "unit": "g", "ref_type": "rezeptzeile", "ref_id": 7},
        ]})
    assert r.status_code == 200, r.text
    ereignisse = r.json()
    assert [e["source"] for e in ereignisse] == ["mealprep", "mealprep"]
    from app.models import ConsumptionEvent
    db_session.expire_all()
    zeilen = {e.id: e for e in db_session.query(ConsumptionEvent).all()}
    e1, e2 = (zeilen[ereignisse[0]["id"]], zeilen[ereignisse[1]["id"]])
    assert (e1.ref_type, e1.ref_id) == ("recipe", 42)
    assert (e2.ref_type, e2.ref_id) == ("rezeptzeile", 7)


def test_mindestbestand_nicht_negativ_und_einheit_nicht_allein(client):
    """Vorher: min_stock ohne Untergrenze; Einheitenwechsel liess die Zahl stehen."""
    mehl = _produkt(client, "Mehl", min_stock=500, min_stock_unit="g")
    r = client.put(f"/api/products/{mehl}", json={"min_stock": -1})
    assert r.status_code == 422, r.text
    r = client.put(f"/api/products/{mehl}", json={"min_stock_unit": "piece"})
    assert r.status_code == 422, r.text
    assert "Einheit" in r.text
    r = client.put(f"/api/products/{mehl}", json={"min_stock": 3, "min_stock_unit": "piece"})
    assert r.status_code == 200, r.text
    assert r.json()["min_stock"] == 3 and r.json()["min_stock_unit"] == "piece"
    # Gleiche Einheit nochmal nennen ist kein Wechsel.
    r = client.put(f"/api/products/{mehl}", json={"min_stock_unit": "piece"})
    assert r.status_code == 200, r.text
