"""Planbar (Owner 2026-11-14): nur Ungeoeffnetes ausserhalb des Kuehlschranks
zaehlt fuer den Mindestbestand; Angebrochenes geht nur ganz ab."""

from datetime import date


def _produkt(client, name="Milch", **kw) -> int:
    body = {"name": name, "default_unit": "ml", "min_stock": 1000, "min_stock_unit": "ml",
            "max_stock": 2000, **kw}
    return client.post("/api/products", json=body).json()["id"]


def _platz(client, name, angebrochen=False, eltern_id=None, art="raum") -> int:
    r = client.post("/api/plaetze", json={"name": name, "art": art, "eltern_id": eltern_id,
                                          "gilt_angebrochen": angebrochen})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _posten(client, pid, menge, platz_id=None, **kw) -> dict:
    r = client.post("/api/stock", json={"product_id": pid, "quantity": menge, "unit": "ml",
                                        "platz_id": platz_id, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _vorschlag(client, pid):
    return next((x for x in client.get("/api/shopping-list").json() if x["product_id"] == pid), None)


def test_kuehlschrank_zaehlt_nicht_fuer_den_mindestbestand(client):
    pid = _produkt(client)
    kuehl = _platz(client, "Kühlschrank", angebrochen=True)
    posten = _posten(client, pid, 1000, platz_id=kuehl)
    assert posten["angebrochen"] is True
    v = _vorschlag(client, pid)
    assert v["reason"] == "low_stock" and v["suggested_quantity"] == 2000
    assert v["current_stock"] == 0


def test_fach_im_kuehlschrank_erbt_den_schalter(client):
    pid = _produkt(client)
    kuehl = _platz(client, "Kühlschrank", angebrochen=True)
    regal = _platz(client, "Tür", eltern_id=kuehl, art="regal")
    fach = _platz(client, "Oben", eltern_id=regal, art="fach")
    assert _posten(client, pid, 1000, platz_id=fach)["angebrochen"] is True
    assert _vorschlag(client, pid) is not None


def test_vorrat_und_shopfloor_sind_planbar(client):
    pid = _produkt(client)
    vorrat = _platz(client, "Vorratskammer")
    _posten(client, pid, 500, platz_id=vorrat)
    _posten(client, pid, 500)  # noch nicht eingelagert
    assert _vorschlag(client, pid) is None


def test_angebrochen_markiert_zaehlt_nicht_und_laesst_sich_zuruecknehmen(client):
    pid = _produkt(client)
    p = _posten(client, pid, 1000)
    r = client.put(f"/api/stock/{p['id']}", json={"opened_at": date.today().isoformat()})
    assert r.json()["angebrochen"] is True
    assert _vorschlag(client, pid)["current_stock"] == 0
    r = client.put(f"/api/stock/{p['id']}", json={"opened_at": None})
    assert r.json()["angebrochen"] is False
    assert _vorschlag(client, pid) is None


def test_knapp_auf_der_startseite_rechnet_planbar(client):
    pid = _produkt(client)
    kuehl = _platz(client, "Kühlschrank", angebrochen=True)
    _posten(client, pid, 1000, platz_id=kuehl)
    low = client.get("/api/stats/low-stock", params={"bereich": "lebensmittel"}).json()
    assert [x["product_id"] for x in low] == [pid]


def test_teilmenge_nur_aus_ungeoeffnetem(client):
    pid = _produkt(client)
    kuehl = _platz(client, "Kühlschrank", angebrochen=True)
    offen = _posten(client, pid, 1000, platz_id=kuehl, mhd="2026-01-01")
    zu = _posten(client, pid, 1000, mhd="2030-01-01")
    r = client.post("/api/stock/consume", json={"product_id": pid, "amount": 200, "unit": "ml"})
    assert r.status_code == 200, r.text
    assert [e["stock_entry_id"] for e in r.json()] == [zu["id"]]  # nicht der aeltere im Kuehlschrank
    assert client.get(f"/api/stock/{offen['id']}").json()["quantity"] == 1000


def test_teilmenge_ohne_ungeoeffnetes_ist_422(client):
    pid = _produkt(client)
    kuehl = _platz(client, "Kühlschrank", angebrochen=True)
    offen = _posten(client, pid, 1000, platz_id=kuehl)
    r = client.post("/api/stock/consume", json={"product_id": pid, "amount": 200, "unit": "ml"})
    assert r.status_code == 422
    r = client.post("/api/stock/ausbuchen", json={"entry_ids": [offen["id"]], "reason": "verbraucht"})
    assert r.status_code == 200
    assert client.get(f"/api/stock/{offen['id']}").json()["quantity"] == 0


def test_anbrechen_fuer_mealprep(client):
    reis = _produkt(client, "Reis", min_stock=1500, max_stock=3000)
    milch = _produkt(client, "Milch2")
    leer = _produkt(client, "Leer")
    alt = _posten(client, reis, 1000, mhd="2027-01-01")
    _posten(client, reis, 1000, mhd="2028-01-01")
    kuehl = _platz(client, "Kühlschrank", angebrochen=True)
    m = _posten(client, milch, 1000, platz_id=kuehl)
    r = client.post("/api/stock/anbrechen", json={"product_ids": [reis, milch, leer]})
    assert r.status_code == 200, r.text
    erg = {x["product_id"]: x for x in r.json()}
    assert erg[reis] == {"product_id": reis, "ergebnis": "angebrochen", "stock_entry_id": alt["id"]}
    assert erg[milch]["ergebnis"] == "schon_angebrochen" and erg[milch]["stock_entry_id"] == m["id"]
    assert erg[leer]["ergebnis"] == "kein_bestand"
    # Zweimal kochen bricht nicht den zweiten Sack an.
    r = client.post("/api/stock/anbrechen", json={"product_ids": [reis]})
    assert r.json()[0]["ergebnis"] == "schon_angebrochen"
    assert _vorschlag(client, reis)["current_stock"] == 1000


def test_platz_schalter_aendern(client):
    pid = _produkt(client)
    platz = _platz(client, "Kühlschrank")
    _posten(client, pid, 1000, platz_id=platz)
    assert _vorschlag(client, pid) is None
    r = client.put(f"/api/plaetze/{platz}", json={"gilt_angebrochen": True})
    assert r.status_code == 200 and r.json()["gilt_angebrochen"] is True
    assert _vorschlag(client, pid) is not None
