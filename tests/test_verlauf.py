"""Verlauf je Sache (seit 2026-11-21) und leerbare Wertfelder (Stufe 9)."""

from __future__ import annotations


def _platz(client, name, art="raum", eltern_id=None):
    r = client.post("/api/plaetze", json={"name": name, "art": art, "eltern_id": eltern_id})
    assert r.status_code == 201, r.text
    return r.json()


def test_verlauf_liest_sich_ohne_nummern(client):
    keller = _platz(client, "Keller")
    dach = _platz(client, "Dachboden")
    s = client.post("/api/electronics", json={"name": "Bohrmaschine", "platz_id": keller["id"]}).json()
    assert client.put(f"/api/electronics/{s['id']}", json={"platz_id": dach["id"]}).status_code == 200
    assert client.put(f"/api/electronics/{s['id']}", json={"verbleib": "vermisst"}).status_code == 200
    assert client.put(f"/api/electronics/{s['id']}", json={"purchase_price": 89.9}).status_code == 200
    # Der alte Platz wird geloescht: im Verlauf steht dann seine Kennung, keine Zahl.
    assert client.delete(f"/api/plaetze/{keller['id']}").status_code in (200, 204)

    r = client.get(f"/api/electronics/{s['id']}/verlauf")
    assert r.status_code == 200, r.text
    v = r.json()
    nach_feld = {e["feld"]: e for e in v}
    assert nach_feld["purchase_price"]["was"] == "Kaufpreis" and nach_feld["purchase_price"]["neu"] == "89,90 €"
    assert nach_feld["verbleib"]["neu"] == "vermisst"
    umzug = [e for e in v if e["feld"] == "platz_id" and e["neu"] and "Dachboden" in e["neu"]][0]
    assert umzug["alt"] == f"{keller['kennung']} (gelöscht)"
    assert v[0]["am"] >= v[-1]["am"]  # neueste zuerst
    assert client.get("/api/electronics/999999/verlauf").status_code == 422


def test_wertfelder_lassen_sich_leeren(client):
    s = client.post("/api/electronics", json={"name": "Sofa", "category": "Möbel", "purchase_price": 400,
                                              "estimated_resale_value": 150, "warranty_end": "2027-01-01"}).json()
    r = client.put(f"/api/electronics/{s['id']}", json={"purchase_price": None, "category": "  ",
                                                         "warranty_end": None})
    assert r.status_code == 200, r.text
    neu = r.json()
    assert (neu["purchase_price"], neu["category"], neu["warranty_end"]) == (None, None, None)
    assert neu["estimated_resale_value"] == 150  # nicht geschickt, bleibt
    felder = {e["feld"] for e in client.get(f"/api/electronics/{s['id']}/verlauf").json()}
    assert {"purchase_price", "category", "warranty_end"} <= felder


def test_produktfoto_steht_an_posten_platz_und_knapp(client, tmp_path, monkeypatch):
    monkeypatch.setenv("LAGER_FOTO_DIR", str(tmp_path))
    pid = client.post("/api/products", json={"name": "Reis", "default_unit": "g", "min_stock": 5000}).json()["id"]
    foto = client.post(f"/api/products/{pid}/foto", content=b"\xff\xd8\xff\xe0" + b"0" * 32).json()["foto"]
    fach = _platz(client, "Vorratskammer")
    posten = client.post("/api/stock", json={"product_id": pid, "quantity": 1000, "unit": "g",
                                             "platz_id": fach["id"]}).json()
    assert posten["product_foto"] == foto
    ding = client.get(f"/api/plaetze/{fach['id']}").json()["dinge"][0]
    assert (ding["produkt_id"], ding["produkt_foto"]) == (pid, foto)
    knapp = client.get("/api/stats/low-stock").json()
    assert [k["product_foto"] for k in knapp if k["product_id"] == pid] == [foto]
