"""/api/preise/auswertung: Ausgaben, Verlust in Euro, Preis je Produkt, Erloese (Aufgabe 177).

Die Regeln aus app/services/preise.py im Test: ein fehlender Gesamtbetrag wird
aus Einzelpreisen ersetzt und gezaehlt, ein Verlust ohne Preis wird gezaehlt
statt geraten, Einheiten werden nur auf gleicher Basis verglichen.
"""

from __future__ import annotations

from datetime import date

from app.services.preise import monate_bis

HEUTE = date.today()
MONAT = f"{HEUTE.year:04d}-{HEUTE.month:02d}"


def _produkt(client, name, einheit="ml", bereich="lebensmittel"):
    return client.post("/api/products", json={"name": name, "default_unit": einheit,
                                              "bereich": bereich}).json()["id"]


def _posten(client, produkt, menge, einheit="ml", preis=None):
    body = {"product_id": produkt, "quantity": menge, "unit": einheit}
    if preis is not None:
        body["preis"] = preis
    r = client.post("/api/stock", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _einkauf(client, posten, **abschluss):
    r = client.post("/api/laeufe/abschluss", json={"bereich": "lebensmittel", "posten": posten,
                                                  **abschluss})
    assert r.status_code == 200, r.text
    return r.json()


def _auswertung(client, **params):
    r = client.get("/api/preise/auswertung", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_monate_bis_laeuft_ueber_den_jahreswechsel():
    assert monate_bis(date(2026, 2, 10), 4) == ["2025-11", "2025-12", "2026-01", "2026-02"]


def test_leer_liefert_eine_reihe_mit_nullen(client):
    a = _auswertung(client, monate=3)
    assert len(a["monate"]) == 3 and a["monate"][-1]["monat"] == MONAT
    assert a["monate"][-1] == {"monat": MONAT, "ausgaben": 0.0, "einkaeufe": 0,
                               "verlust": 0.0, "erloese": 0.0, "verkaeufe": 0}
    assert a["ausgaben_gesamt"] == 0 and a["preis_je_produkt"] == [] and a["erloese"] == []


def test_ausgaben_je_monat_und_kette(client):
    milch = _produkt(client, "Milch")
    _einkauf(client, [_posten(client, milch, 1000, preis=0.99)], kette="lidl",
             gesamt=12.5, am=HEUTE.isoformat())
    _einkauf(client, [_posten(client, milch, 1000, preis=1.09)], kette="lidl",
             gesamt=7.5, am=HEUTE.isoformat())
    _einkauf(client, [_posten(client, milch, 1000, preis=1.19)], laden="Bauernmarkt",
             gesamt=3.0, am=HEUTE.isoformat())
    _posten(client, milch, 500, preis=0.60)  # ohne Einkauf, zaehlt mit eigenem Preis
    a = _auswertung(client, bereich="lebensmittel", monate=2)
    heute = a["monate"][-1]
    assert heute["ausgaben"] == 23.6 and heute["einkaeufe"] == 3
    assert a["ausgaben_gesamt"] == 23.6
    assert a["je_kette"] == [{"kette": "lidl", "ausgaben": 20.0, "einkaeufe": 2}]
    assert a["einkaeufe_ohne_betrag"] == 0


def test_einkauf_ohne_gesamt_nimmt_einzelpreise_und_zaehlt_das(client):
    milch = _produkt(client, "Milch")
    _einkauf(client, [_posten(client, milch, 1000, preis=0.99),
                      _posten(client, milch, 1000, preis=1.01)],
             laden="Kiosk", am=HEUTE.isoformat())
    a = _auswertung(client, monate=1)
    assert a["monate"][-1]["ausgaben"] == 2.0
    assert a["einkaeufe_ohne_betrag"] == 1 and a["aus_einzelpreisen"] == 2.0


def test_einkauf_ausserhalb_des_fensters_zaehlt_nicht(client):
    milch = _produkt(client, "Milch")
    _einkauf(client, [_posten(client, milch, 1000, preis=0.99)], gesamt=9.0, am="2020-01-05")
    assert _auswertung(client, monate=1)["ausgaben_gesamt"] == 0


def test_bereich_filtert_einkaeufe(client):
    salbe = _produkt(client, "Salbe", "g", bereich="apotheke")
    r = client.post("/api/laeufe/abschluss", json={
        "bereich": "apotheke", "posten": [_posten(client, salbe, 50, "g", preis=4.0)],
        "gesamt": 4.0, "am": HEUTE.isoformat()})
    assert r.status_code == 200, r.text
    assert _auswertung(client, bereich="lebensmittel")["ausgaben_gesamt"] == 0
    assert _auswertung(client, bereich="apotheke")["ausgaben_gesamt"] == 4.0


def test_verlust_in_euro_nur_mit_preis_und_gleicher_einheit(client):
    mehl = _produkt(client, "Mehl", "g")
    _posten(client, mehl, 1000, "g", preis=2.0)   # 0,002 EUR je g
    r = client.post("/api/stock/consume", json={"product_id": mehl, "amount": 0.25,
                                                "unit": "kg", "reason": "weggeworfen"})
    assert r.status_code == 200, r.text
    salz = _produkt(client, "Salz", "g")
    _posten(client, salz, 500, "g")               # kein Preis
    r = client.post("/api/stock/consume", json={"product_id": salz, "amount": 100,
                                                "unit": "g", "reason": "abgelaufen"})
    assert r.status_code == 200, r.text
    r = client.post("/api/stock/consume", json={"product_id": mehl, "amount": 100,
                                                "unit": "g", "reason": "verbraucht"})
    assert r.status_code == 200, r.text
    a = _auswertung(client, bereich="lebensmittel", monate=1)
    assert a["monate"][-1]["verlust"] == 0.5 and a["verlust_gesamt"] == 0.5
    assert a["verlust_ohne_preis"] == 1
    assert a["verlust_je_produkt"] == [{"product_id": mehl, "product_name": "Mehl", "unit": "g",
                                        "euro": 0.5, "menge": 250.0, "ereignisse": 1}]


def test_preis_je_produkt_vergleicht_auf_der_basiseinheit(client):
    mehl = _produkt(client, "Mehl", "g")
    _posten(client, mehl, 1, "kg", preis=1.0)           # 0,001 je g
    _einkauf(client, [_posten(client, mehl, 500, "g", preis=0.75)], kette="netto")  # 0,0015 je g
    _einkauf(client, [_posten(client, mehl, 1000, "g", preis=0.90)], kette="lidl")  # 0,0009 je g
    _produkt(client, "Salz", "g")  # ohne Preis: fehlt
    [z] = _auswertung(client, bereich="lebensmittel")["preis_je_produkt"]
    assert (z["product_name"], z["unit"], z["posten"]) == ("Mehl", "g", 3)
    assert z["letzter"] == 0.0009 and z["tiefst"] == 0.0009 and z["hoechst"] == 0.0015
    assert z["mittel"] == round((0.001 + 0.0015 + 0.0009) / 3, 6)
    assert z["tiefste_kette"] == "lidl"


def test_erloese_aus_verkaeufen_gegen_den_kaufpreis(client):
    r = client.post("/api/electronics", json={"name": "Akkuschrauber", "purchase_price": 80})
    assert r.status_code == 201, r.text
    s = r.json()
    r = client.post(f"/api/electronics/{s['id']}/abgang",
                    json={"abgang": "verkauft", "erloes": 55, "plattform": "Kleinanzeigen",
                          "am": HEUTE.isoformat()})
    assert r.status_code == 200, r.text
    r = client.post("/api/electronics", json={"name": "Alte Lampe"})
    r = client.post(f"/api/electronics/{r.json()['id']}/abgang", json={"abgang": "weg"})
    assert r.status_code == 200, r.text
    a = _auswertung(client, bereich="technik", monate=1)
    assert a["monate"][-1]["erloese"] == 55.0 and a["monate"][-1]["verkaeufe"] == 1
    assert a["erloese"] == [{"id": s["id"], "name": "Akkuschrauber", "am": HEUTE.isoformat(),
                             "erloes": 55.0, "kaufpreis": 80.0, "plattform": "Kleinanzeigen"}]
    # Der Kaufpreis der Sache ohne Einkauf zaehlt als Ausgabe im Bereich Technik.
    assert a["ausgaben_gesamt"] == 80.0
    assert _auswertung(client, bereich="lebensmittel")["erloese"] == []
