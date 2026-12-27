"""Werkstatt-Material (Stufe 6): Fach waehlen oder scannen, Namen Zeile um Zeile."""

from __future__ import annotations


def _platz(client, name, art, eltern=None):
    resp = client.post("/api/plaetze", json={"name": name, "art": art, "eltern_id": eltern})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _fach(client):
    raum = _platz(client, "Keller", "raum")
    regal = _platz(client, "Werkbank", "regal", raum["id"])
    return _platz(client, "Schublade 1", "fach", regal["id"])


def _einbuchen(client, namen, **platz):
    resp = client.post("/api/werkstatt", json={"namen": namen, **platz})
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_einbuchen_per_etikett_zeile_um_zeile(client):
    fach = _fach(client)
    aus = _einbuchen(client, ["Schrauben M6", "  Dübel   8 mm ", "", "schrauben m6"],
                     platz_kennung=fach["kennung"].lower())
    # Leere Zeile faellt, die doppelte in derselben Eingabe zaehlt einmal, Leerraum wird glatt.
    assert [d["name"] for d in aus["neu"]] == ["Schrauben M6", "Dübel 8 mm"]
    assert aus["pfad"] == "Keller › Werkbank › Schublade 1"

    liste = client.get("/api/werkstatt").json()
    assert liste["anzahl"] == 2
    assert [f["kennung"] for f in liste["faecher"]] == [fach["kennung"]]


def test_gleicher_name_im_selben_fach_nur_einmal_im_anderen_erlaubt(client):
    fach = _fach(client)
    _einbuchen(client, ["Schrauben M6"], platz_id=fach["id"])
    zweit = _einbuchen(client, ["Schrauben M6", "Kabelbinder"], platz_id=fach["id"])
    assert zweit["schon_da"] == ["Schrauben M6"]
    assert [d["name"] for d in zweit["neu"]] == ["Kabelbinder"]
    # Ohne Fach ist ein eigener Ort: dort darf derselbe Name noch einmal liegen.
    ohne = _einbuchen(client, ["Schrauben M6"])
    assert len(ohne["neu"]) == 1


def test_ohne_fach_liegt_auf_dem_shopfloor_und_steht_vorn(client):
    fach = _fach(client)
    _einbuchen(client, ["Lötzinn"], platz_id=fach["id"])
    _einbuchen(client, ["Ersatzklingen"])
    faecher = client.get("/api/werkstatt").json()["faecher"]
    assert faecher[0]["platz_id"] is None
    assert [d["name"] for d in faecher[0]["dinge"]] == ["Ersatzklingen"]
    shopfloor = client.get("/api/shopfloor").json()
    namen = [d["name"] for g in shopfloor["gruppen"] for d in g["dinge"]]
    assert "Ersatzklingen" in namen and "Lötzinn" not in namen


def test_suche_findet_das_ding_mit_seinem_fach(client):
    fach = _fach(client)
    _einbuchen(client, ["Schleifpapier 120er"], platz_id=fach["id"])
    treffer = client.get("/api/suche", params={"q": "schleifpapier"}).json()["dinge"]
    assert len(treffer) == 1
    assert treffer[0]["bereich"] == "werkstatt"
    assert treffer[0]["platz_pfad"] == "Keller › Werkbank › Schublade 1"


def test_umbenennen_und_verschieben(client):
    fach = _fach(client)
    anderes = _platz(client, "Schublade 2", "fach", fach["eltern_id"])
    ding = _einbuchen(client, ["Bits"], platz_id=fach["id"])["neu"][0]

    resp = client.put(f"/api/werkstatt/{ding['id']}", json={"name": "Bits Torx", "platz_kennung": anderes["kennung"]})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"id": ding["id"], "name": "Bits Torx", "platz_id": anderes["id"]}

    # Nur der Name: das Fach bleibt.
    assert client.put(f"/api/werkstatt/{ding['id']}", json={"name": "Bits"}).json()["platz_id"] == anderes["id"]
    # Fach ausdruecklich leer: auf den Shopfloor.
    assert client.put(f"/api/werkstatt/{ding['id']}", json={"platz_id": None}).json()["platz_id"] is None
    verlauf = client.get(f"/api/electronics/{ding['id']}/verlauf").json()
    assert {v["feld"] for v in verlauf} >= {"name", "platz_id", "verbleib"}


def test_loeschen_geht_in_den_papierkorb(client):
    ding = _einbuchen(client, ["Holzleim"])["neu"][0]
    assert client.delete(f"/api/werkstatt/{ding['id']}").status_code == 204
    assert client.get("/api/werkstatt").json()["anzahl"] == 0
    korb = client.get("/api/papierkorb").json()
    assert len(korb) == 1 and korb[0]["titel"].endswith("Holzleim")


def test_fremde_sache_ist_kein_werkstatt_ding(client):
    technik = client.post("/api/electronics", json={"name": "Laptop"}).json()
    assert client.put(f"/api/werkstatt/{technik['id']}", json={"name": "x"}).status_code == 422
    assert client.delete(f"/api/werkstatt/{technik['id']}").status_code == 422


def test_fehler_unbekanntes_etikett_und_leere_eingabe(client):
    resp = client.post("/api/werkstatt", json={"namen": ["Nägel"], "platz_kennung": "L-999"})
    assert resp.status_code == 422
    assert client.post("/api/werkstatt", json={"namen": ["", "  "]}).status_code == 422
    assert client.get("/api/werkstatt").json()["anzahl"] == 0


def test_kachelsatz(client):
    satz = lambda: {b["schluessel"]: b for b in client.get("/api/bereiche").json()}["werkstatt"]["satz"]
    assert satz()["schluessel"] == "leer"
    fach = _fach(client)
    _einbuchen(client, ["Nägel", "Schrauben"], platz_id=fach["id"])
    assert satz()["schluessel"] == "ruhig"
    assert satz()["text"] == "2 Dinge in 1 Fach."
    _einbuchen(client, ["Spachtel"])
    s = satz()
    assert s["schluessel"] == "ohne_fach" and s["anzahl"] == 1 and s["blockiert"] is False
