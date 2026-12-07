"""Stufe 8, Inventur je Fach: Abweichungen auf die Bestaetigungsliste, nichts bucht von selbst.

Arten und Regeln in app/services/inventur.py.
"""

from __future__ import annotations

from sqlalchemy import select

from app.models import ConsumptionEvent


def _inventur_buchungen(db):
    return db.execute(select(ConsumptionEvent).where(ConsumptionEvent.reason == "inventur")).scalars().all()


def _platz(client, name, art="raum", eltern_id=None):
    r = client.post("/api/plaetze", json={"name": name, "art": art, "eltern_id": eltern_id})
    assert r.status_code == 201, r.text
    return r.json()


def _sache(client, name, **mehr):
    r = client.post("/api/electronics", json={"name": name, **mehr})
    assert r.status_code == 201, r.text
    return r.json()


def _sache_holen(client, sid):
    return client.get(f"/api/electronics/{sid}").json()


def _produkt(client, name, einheit="g"):
    return client.post("/api/products", json={"name": name, "default_unit": einheit}).json()["id"]


def _posten(client, produkt, menge, platz_id, einheit="g"):
    r = client.post("/api/stock", json={"product_id": produkt, "quantity": menge, "unit": einheit,
                                        "platz_id": platz_id})
    assert r.status_code == 201, r.text
    return r.json()


def _inventur(client, platz_id, stuecke=(), posten=()):
    r = client.post("/api/inventur", json={"platz_id": platz_id, "stuecke": list(stuecke),
                                           "posten": list(posten)})
    assert r.status_code == 201, r.text
    return r.json()


def _arten(inv):
    return sorted((a["art"], a["name"]) for a in inv["abweichungen"])


def test_alles_da_ist_sofort_erledigt(client):
    fach = _platz(client, "Fach A")
    s = _sache(client, "Bohrmaschine", platz_id=fach["id"])
    mehl = _produkt(client, "Mehl")
    p = _posten(client, mehl, 1000, fach["id"])
    inv = _inventur(client, fach["id"], stuecke=[s["kennung"]], posten=[{"id": p["id"], "menge": 1000}])
    assert inv["abweichungen"] == [] and inv["zustand"] == "erledigt"
    assert (inv["erwartet_sachen"], inv["erwartet_posten"], inv["gesehen_stuecke"]) == (1, 1, 1)


def test_fehlt_fremd_gefunden_menge_unbekannt_ohne_buchung(client):
    fach = _platz(client, "Fach A")
    anderes = _platz(client, "Fach B")
    hier = _sache(client, "Bohrmaschine", platz_id=fach["id"])
    weg = _sache(client, "Zollstock", platz_id=anderes["id"])
    vermisst = _sache(client, "Wasserwaage", platz_id=fach["id"])
    r = client.put(f"/api/electronics/{vermisst['id']}", json={"verbleib": "vermisst"})
    assert r.status_code == 200, r.text
    mehl = _produkt(client, "Mehl")
    p = _posten(client, mehl, 1000, fach["id"])

    inv = _inventur(client, fach["id"],
                    stuecke=[weg["kennung"], vermisst["kennung"], "XYZ-999"],
                    posten=[{"id": p["id"], "menge": 400}])
    assert _arten(inv) == [("fehlt", "Bohrmaschine"), ("fremd", "Zollstock"),
                           ("gefunden", "Wasserwaage"), ("menge", "Mehl"), ("unbekannt", "XYZ-999")]
    assert inv["zustand"] == "offen" and inv["offen"] == 4  # unbekannt ist nur ein Hinweis
    # Nichts gebucht:
    assert _sache_holen(client, hier["id"])["verbleib"] == "eingelagert"
    assert _sache_holen(client, weg["id"])["platz_id"] == anderes["id"]
    assert _sache_holen(client, vermisst["id"])["verbleib"] == "vermisst"
    assert client.get(f"/api/stock/{p['id']}").json()["quantity"] == 1000
    assert client.get("/api/inventur").json()[0]["id"] == inv["id"]


def test_uebernehmen_aendert_verbleib_platz_und_menge(client, db_session):
    fach = _platz(client, "Fach A")
    anderes = _platz(client, "Fach B")
    hier = _sache(client, "Bohrmaschine", platz_id=fach["id"])
    weg = _sache(client, "Zollstock", platz_id=anderes["id"])
    mehl = _produkt(client, "Mehl")
    p = _posten(client, mehl, 1000, fach["id"])
    inv = _inventur(client, fach["id"], stuecke=[weg["kennung"]], posten=[{"id": p["id"], "menge": 400}])
    nr = {a["art"]: a["nr"] for a in inv["abweichungen"]}

    for art in ("fehlt", "fremd", "menge"):
        r = client.post(f"/api/inventur/{inv['id']}/abweichung/{nr[art]}", json={"entscheidung": "uebernehmen"})
        assert r.status_code == 200, r.text
    inv = r.json()
    assert inv["zustand"] == "erledigt" and inv["offen"] == 0
    assert _sache_holen(client, hier["id"])["verbleib"] == "vermisst"
    z = _sache_holen(client, weg["id"])
    assert (z["platz_id"], z["verbleib"]) == (fach["id"], "eingelagert")
    posten = client.get(f"/api/stock/{p['id']}").json()
    assert posten["quantity"] == 400
    # Weniger gezaehlt: eine Buchung mit Grund inventur fuer die Differenz, keine Verschwendung.
    inventur = _inventur_buchungen(db_session)
    assert len(inventur) == 1 and inventur[0].amount == 600 and inventur[0].ref_id == inv["id"]
    assert client.get("/api/stats/waste", params={"days": 30}).json()["total_events"] == 0

    r = client.post(f"/api/inventur/{inv['id']}/abweichung/{nr['menge']}", json={"entscheidung": "uebernehmen"})
    assert r.status_code == 422  # schon entschieden


def test_verwerfen_laesst_alles_wie_es_war(client):
    fach = _platz(client, "Fach A")
    s = _sache(client, "Bohrmaschine", platz_id=fach["id"])
    inv = _inventur(client, fach["id"])
    assert _arten(inv) == [("fehlt", "Bohrmaschine")]
    r = client.post(f"/api/inventur/{inv['id']}/abweichung/1", json={"entscheidung": "verwerfen"})
    assert r.status_code == 200 and r.json()["zustand"] == "erledigt"
    assert _sache_holen(client, s["id"])["verbleib"] == "eingelagert"


def test_mehr_gezaehlt_setzt_nur_die_menge(client, db_session):
    fach = _platz(client, "Fach A")
    mehl = _produkt(client, "Mehl")
    p = _posten(client, mehl, 500, fach["id"])
    inv = _inventur(client, fach["id"], posten=[{"id": p["id"], "menge": 800}])
    client.post(f"/api/inventur/{inv['id']}/abweichung/1", json={"entscheidung": "uebernehmen"})
    assert client.get(f"/api/stock/{p['id']}").json()["quantity"] == 800
    assert _inventur_buchungen(db_session) == []


def test_strichcode_trifft_erst_das_stueck_hier_dann_das_fremde(client):
    fach = _platz(client, "Fach A")
    anderes = _platz(client, "Fach B")
    ean = "4006680069487"
    a = _sache(client, "Film A", platz_id=fach["id"], barcode=ean, bereich="medien")
    b = _sache(client, "Film A", platz_id=anderes["id"], barcode=ean, bereich="medien")
    inv = _inventur(client, fach["id"], stuecke=[ean])
    assert inv["abweichungen"] == []  # das Stueck hier zuerst
    client.post(f"/api/inventur/{inv['id']}/verwerfen")
    inv = _inventur(client, fach["id"], stuecke=[ean, ean])
    assert _arten(inv) == [("fremd", "Film A")]
    assert inv["abweichungen"][0]["ziel_id"] == b["id"] and a["id"] != b["id"]


def test_zweite_offene_inventur_am_platz_wird_abgewiesen(client):
    fach = _platz(client, "Fach A")
    _sache(client, "Bohrmaschine", platz_id=fach["id"])
    inv = _inventur(client, fach["id"])
    assert inv["zustand"] == "offen"
    r = client.post("/api/inventur", json={"platz_id": fach["id"], "stuecke": [], "posten": []})
    assert r.status_code == 422
    r = client.post(f"/api/inventur/{inv['id']}/verwerfen")
    assert r.status_code == 200 and r.json()["zustand"] == "verworfen"
    assert client.get("/api/inventur").json() == []


def test_fremder_posten_wird_abgewiesen(client):
    fach = _platz(client, "Fach A")
    anderes = _platz(client, "Fach B")
    mehl = _produkt(client, "Mehl")
    p = _posten(client, mehl, 500, anderes["id"])
    r = client.post("/api/inventur", json={"platz_id": fach["id"], "posten": [{"id": p["id"], "menge": 1}]})
    assert r.status_code == 422


def _gang(client, platz_id, faecher):
    return client.post("/api/inventur", json={"platz_id": platz_id, "faecher": faecher})


def test_mehrere_faecher_ein_umgeraeumtes_stueck_ist_nur_fremd(client):
    """Stueck aus Fach A liegt in Fach B: genau eine Abweichung (fremd nach B), kein fehlt in A.
    Ein Fach, das nicht gezaehlt wurde, meldet nichts als fehlend."""
    keller = _platz(client, "Keller")
    regal = _platz(client, "Regal", "regal", keller["id"])
    a = _platz(client, "Fach A", "fach", regal["id"])
    b = _platz(client, "Fach B", "fach", regal["id"])
    c = _platz(client, "Fach C", "fach", regal["id"])
    umgeraeumt = _sache(client, "Zollstock", platz_id=a["id"])
    fehlt = _sache(client, "Bohrmaschine", platz_id=a["id"])
    _sache(client, "Akkuschrauber", platz_id=c["id"])  # Fach C wird nicht gezaehlt
    mehl = _produkt(client, "Mehl")
    p = _posten(client, mehl, 1000, b["id"])

    r = _gang(client, regal["id"], [
        {"platz_id": a["id"], "stuecke": []},
        {"platz_id": b["id"], "stuecke": [umgeraeumt["kennung"]], "posten": [{"id": p["id"], "menge": 800}]},
    ])
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["faecher"] == 2 and inv["platz_id"] == regal["id"]
    assert _arten(inv) == [("fehlt", "Bohrmaschine"), ("fremd", "Zollstock"), ("menge", "Mehl")]
    nach_art = {x["art"]: x for x in inv["abweichungen"]}
    assert nach_art["fremd"]["fach_id"] == b["id"] and nach_art["fehlt"]["fach_id"] == a["id"]
    assert nach_art["menge"]["fach"].endswith("Fach B")

    r = client.post(f"/api/inventur/{inv['id']}/abweichung/{nach_art['fremd']['nr']}",
                    json={"entscheidung": "uebernehmen"})
    assert r.status_code == 200, r.text
    z = _sache_holen(client, umgeraeumt["id"])
    assert (z["platz_id"], z["verbleib"]) == (b["id"], "eingelagert")


def test_mehrere_faecher_strichcode_trifft_erst_den_gang(client):
    keller = _platz(client, "Keller")
    regal = _platz(client, "Regal", "regal", keller["id"])
    a = _platz(client, "Fach A", "fach", regal["id"])
    b = _platz(client, "Fach B", "fach", regal["id"])
    woanders = _platz(client, "Dachboden")
    _sache(client, "Disc woanders", barcode="4006381333931", platz_id=woanders["id"])
    im_gang = _sache(client, "Disc im Gang", barcode="4006381333931", platz_id=a["id"])
    inv = _gang(client, regal["id"], [{"platz_id": a["id"]},
                                      {"platz_id": b["id"], "stuecke": ["4006381333931"]}]).json()
    fremd = [x for x in inv["abweichungen"] if x["art"] == "fremd"]
    assert [x["ziel_id"] for x in fremd] == [im_gang["id"]]
    assert not [x for x in inv["abweichungen"] if x["art"] == "fehlt"]


def test_mehrere_faecher_pruefungen(client):
    keller = _platz(client, "Keller")
    regal = _platz(client, "Regal", "regal", keller["id"])
    a = _platz(client, "Fach A", "fach", regal["id"])
    draussen = _platz(client, "Dachboden")
    r = _gang(client, regal["id"], [{"platz_id": draussen["id"]}])
    assert r.status_code == 422 and "nicht unter" in r.text
    r = _gang(client, regal["id"], [{"platz_id": a["id"]}, {"platz_id": a["id"]}])
    assert r.status_code == 422 and "doppelt" in r.text
    # Eine offene Inventur am Fach sperrt auch den Gang, der dieses Fach zaehlt.
    _sache(client, "Bohrmaschine", platz_id=a["id"])
    assert _inventur(client, a["id"])["zustand"] == "offen"
    r = _gang(client, keller["id"], [{"platz_id": regal["id"]}, {"platz_id": a["id"]}])
    assert r.status_code == 422 and "offen" in r.text


def test_packung_ohne_posten_heisst_beim_namen(client):
    """Ein Strichcode, dessen Produkt im Fach keinen Posten hat: Hinweis mit Produktname."""
    fach = _platz(client, "Fach A")
    r = client.post("/api/products", json={"name": "Haferflocken", "barcode": "4001234567890"})
    assert r.status_code == 201, r.text
    inv = _inventur(client, fach["id"], stuecke=["4001234567890"])
    assert _arten(inv) == [("unbekannt", "Haferflocken (Vorrat, kein Posten in diesem Fach)")]
    assert inv["abweichungen"][0]["ist"] == "4001234567890"


def test_posten_am_platz_nennt_strichcode_und_packung(client):
    """Fuer die Inventur per Strichcode in der App: Strichcode, Menge, Einheit, Packung."""
    fach = _platz(client, "Fach A")
    r = client.post("/api/products", json={"name": "Haferflocken", "barcode": "4001234567890",
                                           "default_unit": "g", "typical_pack_sizes": [500]})
    assert r.status_code == 201, r.text
    hafer = r.json()["id"]
    _posten(client, hafer, 1000, fach["id"])
    _posten(client, _produkt(client, "Eier", "Stk"), 6, fach["id"], einheit="Stk")
    dinge = {d["name"]: d for d in client.get(f"/api/plaetze/{fach['id']}").json()["dinge"]}
    h, e = dinge["Haferflocken"], dinge["Eier"]
    assert (h["barcode"], h["menge"], h["einheit"], h["packung"]) == ("4001234567890", 1000, "g", 500)
    assert (e["barcode"], e["menge"], e["einheit"], e["packung"]) == (None, 6, "piece", None)
