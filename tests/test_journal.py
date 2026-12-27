"""Bewegungsjournal (seit 2026-11-30, `app/services/journal.py`)."""

from __future__ import annotations


def _platz(client, name):
    r = client.post("/api/plaetze", json={"name": name, "art": "raum"})
    assert r.status_code == 201, r.text
    return r.json()


def _journal(client, **params):
    r = client.get("/api/journal", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _zeilen(j, name):
    return [(e["art"], e["was"]) for e in j["eintraege"] if name in e["name"]][::-1]


def test_vorrat_eingang_umlagern_verbrauch_loeschen(client):
    keller = _platz(client, "Keller")
    kueche = _platz(client, "Küche")
    pid = client.post("/api/products", json={"name": "Reis", "default_unit": "g"}).json()["id"]
    e = client.post("/api/stock", json={"product_id": pid, "quantity": 1000, "unit": "g",
                                        "platz_id": keller["id"]}).json()
    assert client.put(f"/api/stock/{e['id']}", json={"platz_id": kueche["id"]}).status_code == 200
    assert client.post("/api/stock/consume", json={"product_id": pid, "amount": 250,
                                                   "unit": "g"}).status_code == 200
    assert client.post("/api/stock/consume", json={"product_id": pid, "amount": 50, "unit": "g",
                                                   "reason": "weggeworfen"}).status_code == 200

    j = _journal(client)
    assert _zeilen(j, "Reis") == [("eingang", "Eingebucht"), ("bewegung", "Umgelagert"),
                                  ("abgang", "Verbraucht"), ("abgang", "Weggeworfen")]
    nach_was = {x["was"]: x for x in j["eintraege"]}
    # Der Eingang nennt den Platz von damals, nicht die Küche von heute.
    assert keller["kennung"] in nach_was["Eingebucht"]["nach"]
    assert nach_was["Eingebucht"]["menge"] == 1000 and nach_was["Eingebucht"]["unit"] == "g"
    assert kueche["kennung"] in nach_was["Umgelagert"]["nach"]
    assert kueche["kennung"] in nach_was["Verbraucht"]["von"]
    assert j["zaehler"] == {"eingang": 1, "abgang": 2, "bewegung": 1, "korrektur": 0}
    nur = _journal(client, art="abgang")
    assert {x["was"] for x in nur["eintraege"]} == {"Verbraucht", "Weggeworfen"}
    assert nur["zaehler"] == j["zaehler"]


def test_geloeschter_posten_nimmt_seinen_verbrauch_mit(client):
    """Loeschen heisst Fehlbuchung: Eingang und Verbrauch verschwinden, der Vermerk bleibt."""
    pid = client.post("/api/products", json={"name": "Mehl", "default_unit": "g"}).json()["id"]
    e = client.post("/api/stock", json={"product_id": pid, "quantity": 1000, "unit": "g"}).json()
    assert client.post("/api/stock/consume", json={"product_id": pid, "amount": 100,
                                                   "unit": "g"}).status_code == 200
    assert client.delete(f"/api/stock/{e['id']}").status_code == 204
    j = _journal(client)
    assert _zeilen(j, "Mehl") == [("korrektur", "Gelöscht")]
    assert j["eintraege"][0]["menge"] == 900
    eintrag = next(k for k in client.get("/api/papierkorb").json() if k["art"] == "posten")
    assert client.post(f"/api/papierkorb/{eintrag['id']}/wiederherstellen").status_code == 200
    assert client.get(f"/api/stock/{e['id']}").json()["quantity"] == 900
    assert [x["was"] for x in _journal(client, art="abgang")["eintraege"]] == ["Verbraucht"]


def test_sache_heraus_vermisst_gefunden_verkauft(client):
    keller = _platz(client, "Keller")
    s = client.post("/api/electronics", json={"name": "Akkuschrauber",
                                              "platz_id": keller["id"]}).json()
    assert client.put(f"/api/electronics/{s['id']}",
                      json={"verbleib": "shopfloor", "shopfloor_grund": "im_einsatz"}).status_code == 200
    assert client.put(f"/api/electronics/{s['id']}", json={"verbleib": "vermisst"}).status_code == 200
    assert client.put(f"/api/electronics/{s['id']}", json={"verbleib": "eingelagert"}).status_code == 200
    assert client.post(f"/api/electronics/{s['id']}/abgang",
                       json={"abgang": "verkauft", "erloes": 30}).status_code == 200

    j = _journal(client)
    assert _zeilen(j, "Akkuschrauber") == [
        ("eingang", "Angelegt"), ("bewegung", "Herausgenommen: Im Einsatz"),
        ("korrektur", "Vermisst"), ("korrektur", "Gefunden"), ("abgang", "Verkauft")]
    gefunden = [x for x in j["eintraege"] if x["was"] == "Gefunden"][0]
    assert keller["kennung"] in gefunden["nach"]
    assert s["kennung"] in gefunden["name"]


def test_inventur_mehr_ist_korrektur_und_bereich_filtert(client, db_session):
    from app.models import StockEntry
    from app.services.plaetze import protokolliere

    pid = client.post("/api/products", json={"name": "Nudeln", "default_unit": "g"}).json()["id"]
    e = client.post("/api/stock", json={"product_id": pid, "quantity": 500, "unit": "g"}).json()
    client.post("/api/electronics", json={"name": "Lötkolben"})
    posten = db_session.get(StockEntry, e["id"])
    # Inventur fand 200 g mehr, danach buchte ein Lauf 200 g auf denselben Posten nach.
    protokolliere(db_session, "posten", posten.id, "inventur", 500, 700)
    protokolliere(db_session, "posten", posten.id, "quantity", 700, 900)
    posten.quantity, posten.eingangsmenge = 900, 700
    db_session.commit()

    lebensmittel = _journal(client, bereich="lebensmittel")
    assert _zeilen(lebensmittel, "Nudeln") == [("eingang", "Eingebucht"),
                                               ("korrektur", "Inventur: mehr gezählt"),
                                               ("eingang", "Nachgebucht")]
    assert all(x["bereich"] == "lebensmittel" for x in lebensmittel["eintraege"])
    assert [x["menge"] for x in lebensmittel["eintraege"]][::-1] == [500, 200, 200]
    assert _zeilen(_journal(client, bereich="technik"), "Lötkolben") == [("eingang", "Angelegt")]


def test_grenze_kuerzt(client):
    for n in range(3):
        client.post("/api/electronics", json={"name": f"Ding {n}"})
    j = _journal(client, grenze=2)
    assert j["gekuerzt"] and len(j["eintraege"]) == 2
    assert client.get("/api/journal", params={"art": "quatsch"}).status_code == 422
