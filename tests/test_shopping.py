"""Tests für /api/shopping-list + /api/forecast."""

from datetime import date, timedelta


def _create_product(client, name: str, **kwargs) -> int:
    body = {"name": name, "default_unit": "g", **kwargs}
    return client.post("/api/products", json=body).json()["id"]


def test_shopping_list_low_stock_takes_priority(client):
    pid = _create_product(client, "Reis", min_stock=500, min_stock_unit="g")
    client.post("/api/stock", json={"product_id": pid, "quantity": 100, "unit": "g"})

    items = client.get("/api/shopping-list").json()
    assert len(items) == 1
    assert items[0]["product_id"] == pid
    assert items[0]["reason"] == "low_stock"
    assert items[0]["suggested_quantity"] == 400  # deficit
    assert items[0]["current_stock"] == 100


def test_shopping_list_expiring_soon(client):
    pid = _create_product(client, "Joghurt")
    soon = (date.today() + timedelta(days=3)).isoformat()
    client.post("/api/stock", json={
        "product_id": pid, "quantity": 200, "unit": "g", "mhd": soon,
    })

    items = client.get("/api/shopping-list").json()
    expiring = [i for i in items if i["reason"] == "expiring_soon"]
    assert expiring
    assert expiring[0]["product_id"] == pid


def test_abgelaufenes_tragt_eigene_begruendung(client):
    """Abgelaufen ist nicht "bald ablaufend".

    Bis zum 2026-10-24 filterte `_expiring_products` nur nach oben
    (`mhd <= heute + 7`) und etikettierte alles als `expiring_soon`. Gemessen am
    Live-Dienst trugen damit alle sieben Vorschlaege dieses Etikett, und kein
    einziger Posten lief wirklich bald ab -- der juengste war 235 Tage hin.
    Wer "bald" liest, sortiert es als nicht dringend ein und raeumt das alte
    Glas nicht weg.
    """
    pid = _create_product(client, "Brokkoli")
    lange_hin = (date.today() - timedelta(days=200)).isoformat()
    client.post("/api/stock", json={
        "product_id": pid, "quantity": 300, "unit": "g", "mhd": lange_hin,
    })

    items = client.get("/api/shopping-list").json()
    treffer = [i for i in items if i["product_id"] == pid]
    assert len(treffer) == 1
    assert treffer[0]["reason"] == "expired"


def test_mhd_heute_gilt_noch_als_bald_nicht_als_abgelaufen(client):
    """Am MHD-Tag selbst ist die Ware noch gut."""
    pid = _create_product(client, "Joghurt")
    client.post("/api/stock", json={
        "product_id": pid, "quantity": 200, "unit": "g", "mhd": date.today().isoformat(),
    })

    treffer = [i for i in client.get("/api/shopping-list").json() if i["product_id"] == pid]
    assert treffer[0]["reason"] == "expiring_soon"


def test_abgelaufen_schlaegt_bald_ablaufend_beim_gleichen_produkt(client):
    """Ein Produkt, zwei Lots: der Vorschlag nennt die dringendere Handlung.

    Und er nennt nur die abgelaufene Menge: die bald ablaufende soll
    aufgebraucht werden, nicht ersetzt.
    """
    pid = _create_product(client, "Milch")
    client.post("/api/stock", json={
        "product_id": pid, "quantity": 100, "unit": "g",
        "mhd": (date.today() - timedelta(days=10)).isoformat(),
    })
    client.post("/api/stock", json={
        "product_id": pid, "quantity": 200, "unit": "g",
        "mhd": (date.today() + timedelta(days=3)).isoformat(),
    })

    treffer = [i for i in client.get("/api/shopping-list").json() if i["product_id"] == pid]
    assert len(treffer) == 1
    assert treffer[0]["reason"] == "expired"
    assert treffer[0]["suggested_quantity"] == 100
    assert treffer[0]["current_stock"] == 300


def test_shopping_list_low_stock_blocks_other_reasons(client):
    """low_stock muss expiring_soon-Hinweis fürs gleiche Produkt verdrängen."""
    pid = _create_product(client, "Milch", min_stock=1000, min_stock_unit="ml")
    soon = (date.today() + timedelta(days=2)).isoformat()
    client.post("/api/stock", json={
        "product_id": pid, "quantity": 500, "unit": "ml", "mhd": soon,
    })

    items = client.get("/api/shopping-list").json()
    matches = [i for i in items if i["product_id"] == pid]
    assert len(matches) == 1
    assert matches[0]["reason"] == "low_stock"


def test_forecast_expire_kind(client):
    pid = _create_product(client, "Käse")
    in_5 = (date.today() + timedelta(days=5)).isoformat()
    in_30 = (date.today() + timedelta(days=30)).isoformat()
    client.post("/api/stock", json={"product_id": pid, "quantity": 100, "unit": "g", "mhd": in_5})
    client.post("/api/stock", json={"product_id": pid, "quantity": 100, "unit": "g", "mhd": in_30})

    rows = client.get("/api/forecast?days=14&kind=expire").json()
    assert len(rows) == 1
    assert rows[0]["days_left"] == 5
    assert rows[0]["reason"] == "expire"


def test_forecast_unknown_kind_is_422(client):
    resp = client.get("/api/forecast?days=14&kind=bogus")
    assert resp.status_code == 422


def test_shopping_list_empty_when_no_products(client):
    assert client.get("/api/shopping-list").json() == []


def test_weggeworfenes_ist_kein_wochenverbrauch(client):
    """2026-11-08: der ganze Vorrat als abgelaufen ausgebucht ergab 20 Mal
    "reicht keine Woche". Nur Verbrauchtes zaehlt zum Wochenbedarf."""
    eier = _create_product(client, "Eier", default_unit="piece")
    milch = _create_product(client, "Milch", default_unit="ml")
    posten = client.post("/api/stock", json={"product_id": eier, "quantity": 10, "unit": "piece"}).json()
    antwort = client.post("/api/stock/ausbuchen", json={"entry_ids": [posten["id"]], "reason": "abgelaufen"})
    assert antwort.status_code == 200, antwort.text
    client.post("/api/stock", json={"product_id": milch, "quantity": 1000, "unit": "ml"})
    antwort = client.post("/api/stock/consume", json={"product_id": milch, "amount": 1000, "unit": "ml"})
    assert antwort.status_code == 200, antwort.text

    items = client.get("/api/shopping-list").json()
    woche = {i["product_id"] for i in items if i["reason"] == "weekly_average"}
    assert woche == {milch}


def test_unter_minimum_wird_bis_zum_hoechstbestand_aufgefuellt(client):
    pid = _create_product(client, "Reis", min_stock=2, min_stock_unit="kg", max_stock=4)
    client.post("/api/stock", json={"product_id": pid, "quantity": 500, "unit": "g"})

    items = client.get("/api/shopping-list").json()
    assert items[0]["reason"] == "low_stock"
    assert items[0]["suggested_quantity"] == 3500  # bis 4 kg, nicht bis 2 kg


def test_ueber_minimum_unter_hoechstbestand_steht_nichts_an(client):
    pid = _create_product(client, "Reis", min_stock=2000, min_stock_unit="g", max_stock=4000)
    client.post("/api/stock", json={"product_id": pid, "quantity": 2500, "unit": "g"})

    assert client.get("/api/shopping-list").json() == []


def test_hoechstbestand_unter_minimum_ist_422(client):
    r = client.post("/api/products", json={
        "name": "Reis", "default_unit": "g", "min_stock": 2000, "min_stock_unit": "g",
        "max_stock": 1000})
    assert r.status_code == 422


def test_hoechstbestand_laesst_sich_leeren(client):
    pid = _create_product(client, "Reis", min_stock=2000, min_stock_unit="g", max_stock=4000)
    r = client.put(f"/api/products/{pid}", json={"max_stock": None})
    assert r.status_code == 200
    assert r.json()["max_stock"] is None
    client.post("/api/stock", json={"product_id": pid, "quantity": 500, "unit": "g"})
    assert client.get("/api/shopping-list").json()[0]["suggested_quantity"] == 1500
