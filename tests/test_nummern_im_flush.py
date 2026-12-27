"""Mehrere neue Zeilen in einem Flush, waehrend der Papierkorb eine hoehere
Nummer haelt: jede bekommt eine eigene Nummer (vorher UNIQUE-Fehler, alles
zurueckgerollt)."""

from datetime import date, timedelta


def _produkt(client, name):
    return client.post("/api/products", json={"name": name, "default_unit": "g"}).json()["id"]


def _posten(client, pid, menge):
    mhd = (date.today() + timedelta(days=5)).isoformat()
    r = client.post("/api/stock", json={"product_id": pid, "quantity": menge, "unit": "g", "mhd": mhd})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def test_ausbuchen_zweier_posten_mit_verbrauch_im_korb(client):
    pid = _produkt(client, "Hafer")
    a = _posten(client, pid, 100)
    r = client.post("/api/stock/ausbuchen", json={"entry_ids": [a]})
    assert r.status_code == 200, r.text
    verbrauch_a = r.json()[0]["id"]
    assert client.delete(f"/api/stock/{a}").status_code == 204

    b = _posten(client, pid, 200)
    c = _posten(client, pid, 300)
    r = client.post("/api/stock/ausbuchen", json={"entry_ids": [b, c]})
    assert r.status_code == 200, r.text
    ids = [e["id"] for e in r.json()]
    assert len(set(ids)) == 2
    assert verbrauch_a not in ids
    assert client.get(f"/api/stock/{b}").json()["quantity"] == 0
    assert client.get(f"/api/stock/{c}").json()["quantity"] == 0


def test_naechster_flush_zaehlt_neu(client):
    """Der Merker gilt nur im Flush: danach weiter lueckenlos ueber dem Hoechsten."""
    pid = _produkt(client, "Linsen")
    a = _posten(client, pid, 100)
    client.post("/api/stock/ausbuchen", json={"entry_ids": [a]})
    assert client.delete(f"/api/stock/{a}").status_code == 204
    b, c, d = (_posten(client, pid, 50) for _ in range(3))
    erste = [e["id"] for e in client.post("/api/stock/ausbuchen", json={"entry_ids": [b, c]}).json()]
    zweite = [e["id"] for e in client.post("/api/stock/ausbuchen", json={"entry_ids": [d]}).json()]
    assert zweite[0] == max(erste) + 1
