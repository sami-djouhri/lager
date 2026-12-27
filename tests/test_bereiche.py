"""Bereiche: feste Liste, Trennung der Vorräte, ein Satz je Kachel."""

from datetime import date, timedelta

from app.bereiche import BEREICHE, VORRAT_SCHLUESSEL


def _produkt(client, name, bereich=None, **extra):
    body = {"name": name, "default_unit": "piece", **extra}
    if bereich:
        body["bereich"] = bereich
    resp = client.post("/api/products", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _posten(client, pid, tage=None, menge=1):
    body = {"product_id": pid, "quantity": menge, "unit": "piece"}
    if tage is not None:
        body["mhd"] = (date.today() + timedelta(days=tage)).isoformat()
    assert client.post("/api/stock", json=body).status_code == 201


def _saetze(client):
    return {b["schluessel"]: b for b in client.get("/api/bereiche").json()}


def test_liste_fest_und_in_reihenfolge(client):
    antwort = client.get("/api/bereiche").json()
    assert [b["schluessel"] for b in antwort] == [b.schluessel for b in BEREICHE]
    assert len(antwort) == 11  # Konsumgüter seit 2026-11-14


def test_altbestand_ist_lebensmittel(client):
    pid = _produkt(client, "Reis")
    assert client.get(f"/api/products/{pid}").json()["bereich"] == "lebensmittel"


def test_bereich_ohne_produkte_wird_abgewiesen(client):
    for falsch in ("technik", "kleidung", "gibtsnicht"):
        resp = client.post("/api/products", json={"name": f"X {falsch}", "bereich": falsch})
        assert resp.status_code == 422, falsch


def test_vorraete_mischen_sich_nicht(client):
    reis = _produkt(client, "Reis")
    pflaster = _produkt(client, "Pflaster", "apotheke")
    _posten(client, reis, 100)
    _posten(client, pflaster, -3)

    produkte = client.get("/api/products?bereich=apotheke").json()["items"]
    assert [p["name"] for p in produkte] == ["Pflaster"]
    suche = client.get("/api/products?q=e&bereich=lebensmittel").json()["items"]
    assert [p["name"] for p in suche] == ["Reis"]

    bestand = client.get("/api/stock?bereich=lebensmittel").json()["items"]
    assert [e["product_id"] for e in bestand] == [reis]

    frist = client.get("/api/stats/expiry-forecast?bereich=apotheke").json()
    assert [f["product_name"] for f in frist] == ["Pflaster"]


def test_saetze_rangfolge(client):
    """Was blockiert, steht vorn: vorbei vor bald vor knapp vor ruhig."""
    milch = _produkt(client, "Milch")
    _posten(client, milch, -1)
    saft = _produkt(client, "Saft", "getraenke")
    _posten(client, saft, 3)
    seife = _produkt(client, "Seife", "haushalt", min_stock=5)
    _posten(client, seife, None, menge=1)
    samen = _produkt(client, "Tomatensamen", "garten")
    _posten(client, samen, 400)

    s = _saetze(client)
    assert s["lebensmittel"]["satz"]["schluessel"] == "vorbei"
    assert s["lebensmittel"]["satz"]["blockiert"] is True
    assert "über dem MHD" in s["lebensmittel"]["satz"]["text"]
    assert s["getraenke"]["satz"]["schluessel"] == "bald"
    assert s["getraenke"]["satz"]["blockiert"] is False
    assert s["haushalt"]["satz"]["schluessel"] == "knapp"
    assert s["garten"]["satz"]["schluessel"] == "ruhig"
    assert s["apotheke"]["satz"]["schluessel"] == "leer"


def test_alle_bereiche_ausser_filmen_sind_gebaut(client):
    # Seit Stufe 6 (Werkstatt) ist jede Bauart gebaut; Filme & Medien haengt nur
    # an der Anbindung zu medien, die es im Test nicht gibt.
    s = _saetze(client)
    for schluessel in VORRAT_SCHLUESSEL | {"technik", "werkstatt", "kleidung", "saison"}:
        assert s[schluessel]["bereit"] is True, schluessel
    assert s["werkstatt"]["satz"]["schluessel"] == "leer"


def _mit_marktwert(client, db_session, wert, **felder):
    """Eine Sache mit Marktwert von marktdienst (`market_value_eur`), wie ihn der Abgleich setzt."""
    from app.models import Sache
    sid = client.post("/api/electronics", json=felder).json()["id"]
    db_session.get(Sache, sid).market_value_eur = wert
    db_session.commit()
    return sid


def test_technik_satz_zaehlt_wie_das_portfolio(client, db_session):
    _mit_marktwert(client, db_session, 200, name="Alter Laptop", usage_status="reserve")
    _mit_marktwert(client, db_session, 900, name="Server", usage_status="critical")
    satz = _saetze(client)["technik"]["satz"]
    empfohlen = client.get("/api/electronics/portfolio").json()["resale_recommendations"]
    assert satz["schluessel"] == "verkauf"
    assert satz["anzahl"] == len(empfohlen) == 1


def test_vorschlag_nur_fuer_elektronik_mit_marktdienst_wert(client, db_session):
    """Stufe 9 (Owner 2026-11-21): Wert fuer alle Sachen, Vorschlag nur Elektronik UND marktdienst."""
    _mit_marktwert(client, db_session, 400, name="Sofa", category="Möbel", usage_status="reserve")
    _mit_marktwert(client, db_session, 300, name="Kreissäge", category="Werkzeug", usage_status="reserve")
    client.post("/api/electronics", json={"name": "Kamera", "category": "Elektronik",
                                          "usage_status": "reserve", "estimated_resale_value": 500})
    laptop = _mit_marktwert(client, db_session, 250, name="Laptop", category="Elektronik", usage_status="reserve")
    altbestand = _mit_marktwert(client, db_session, 120, name="Konsole", category="Spielkonsole",
                                usage_status="reserve")
    pf = client.get("/api/electronics/portfolio").json()
    assert sorted(r["asset_id"] for r in pf["resale_recommendations"]) == sorted([laptop, altbestand])
    # Der Wert zaehlt trotzdem fuer alle: Sofa, Saege, Kamera (geschaetzt), Laptop, Konsole.
    assert pf["valued_count"] == 5 and pf["market_value_total"] == 400 + 300 + 500 + 250 + 120
    kat = {b["schluessel"]: b for b in client.get("/api/bereiche").json()}["technik"]["kategorien"]
    assert "Möbel" in kat and "Elektronik" in kat


def test_vorratsbereiche_haben_orte(client):
    for b in client.get("/api/bereiche").json():
        if b["bauart"] == "vorrat":
            assert b["orte"], b["schluessel"]


def test_leerer_bereich_verweist_erst_auf_produkte(client):
    assert "Produkte" in _saetze(client)["apotheke"]["satz"]["text"]
    _produkt(client, "Pflaster", "apotheke")
    assert "Einbuchen" in _saetze(client)["apotheke"]["satz"]["text"]


def test_kisten_satz(client):
    s = _saetze(client)
    assert s["kleidung"]["satz"]["schluessel"] == "leer"
    raum = client.post("/api/plaetze", json={"name": "Dachboden", "art": "raum"}).json()
    client.post("/api/plaetze", json={"name": "Winterjacken", "art": "kiste",
                                     "eltern_id": raum["id"], "bereich": "kleidung"})
    s = _saetze(client)
    assert s["kleidung"]["satz"]["schluessel"] == "ohne_inhalt"
    assert s["saison"]["satz"]["schluessel"] == "leer"


def test_vorwarnung_fest_je_bereich(client):
    """Lebensmittel 7 Tage, Apotheke 30, Saatgut bis zum Ende der nächsten Aussaat."""
    milch = _produkt(client, "Milch")
    _posten(client, milch, 20)
    pflaster = _produkt(client, "Pflaster", "apotheke")
    _posten(client, pflaster, 20)

    s = _saetze(client)
    assert s["lebensmittel"]["satz"]["schluessel"] == "ruhig"
    assert s["apotheke"]["satz"]["schluessel"] == "bald"
    assert "in den nächsten 30 Tagen" in s["apotheke"]["satz"]["text"]


def test_aussaat_ende_springt_nach_mai_ins_naechste_jahr():
    from app.bereiche import aussaat_ende, bald_grenze

    assert aussaat_ende(date(2026, 11, 14)) == date(2027, 5, 31)
    assert aussaat_ende(date(2027, 3, 1)) == date(2027, 5, 31)
    assert aussaat_ende(date(2027, 5, 31)) == date(2027, 5, 31)
    assert aussaat_ende(date(2027, 6, 1)) == date(2028, 5, 31)
    assert bald_grenze("garten", date(2026, 11, 14)) == (date(2027, 5, 31), "bis Ende Mai 2027")
    assert bald_grenze("haushalt", date(2026, 11, 14))[0] == date(2026, 11, 21)


def test_saatgut_warnt_vor_der_naechsten_aussaat(client):
    samen = _produkt(client, "Tomatensamen", "garten")
    _posten(client, samen, (aussaat_ende_heute() - date.today()).days)

    satz = _saetze(client)["garten"]["satz"]
    assert satz["schluessel"] == "bald"
    assert "bis Ende Mai" in satz["text"]


def aussaat_ende_heute():
    from app.bereiche import aussaat_ende

    return aussaat_ende(date.today())


def test_leer_unter_mindestbestand_ist_knapp(client):
    reis = _produkt(client, "Reis", min_stock=2)
    _produkt(client, "Paprika")
    satz = _saetze(client)["lebensmittel"]["satz"]
    assert satz["schluessel"] == "knapp"
    assert satz["text"] == "1 Produkt liegt unter dem Mindestbestand."
    _posten(client, reis, None, menge=2)
    assert _saetze(client)["lebensmittel"]["satz"]["schluessel"] == "ruhig"
