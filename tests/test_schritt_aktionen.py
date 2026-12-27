"""Teil 3 des Postausgangs: die uebrigen Aktionen aus dem Keller (Owner 2026-11-11).

Zusagen: jede Aktion bucht genau einmal, ein Feld, das seit dem Scan jemand
anderes geaendert hat, fuehrt nicht aus (Konflikt unter „Klaeren“, `trotzdem`
fuehrt aus), eine Aktion an einem Stueck aus dem Keller wartet auf dessen
Einbuchen, und ein Foto bleibt nicht als base64 in der Datenbank liegen.
"""

from __future__ import annotations

import base64
from unittest.mock import AsyncMock, patch

import pytest

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


@pytest.fixture(autouse=True)
def _kein_openfoodfacts():
    with patch("app.api.routes_laeufe.BarcodeService.lookup", new=AsyncMock(return_value=None)):
        yield


@pytest.fixture
def foto_ablage(tmp_path, monkeypatch):
    monkeypatch.setenv("LAGER_FOTO_DIR", str(tmp_path / "fotos"))
    return tmp_path / "fotos"


def _senden(client, schluessel, art, **anfrage):
    r = client.post("/api/schritte", json={"schluessel": schluessel, "art": art, "anfrage": anfrage,
                                           "gescannt_am": "2026-11-11T19:00:00Z"})
    assert r.status_code == 200, r.text
    return r.json()


def _sache(client, name="Bohrmaschine"):
    r = client.post("/api/laeufe/einbuchen", json={"bereich": "technik", "name": name})
    assert r.status_code == 200, r.text
    return r.json()["sache"]


def _posten(client, menge=3):
    r = client.post("/api/products", json={"name": "Nudeln", "default_unit": "piece"})
    assert r.status_code == 201, r.text
    r = client.post("/api/stock", json={"product_id": r.json()["id"], "quantity": menge, "unit": "piece"})
    assert r.status_code == 201, r.text
    return r.json()


def test_angaben_genau_einmal_und_konflikt(client):
    s = _sache(client)
    a = _senden(client, "aktion-0001", "sache", id=s["id"], felder={"notes": "Akku schwach"},
                vorher={"notes": None})
    assert a["status"] == "erledigt" and a["antwort"]["sache"]["notes"] == "Akku schwach"
    # Zweites Senden: dieselbe Antwort, nichts doppelt.
    assert _senden(client, "aktion-0001", "sache", id=s["id"], felder={"notes": "x"})["antwort"] == a["antwort"]

    # Das Telefon sah noch „leer“, der Dienst steht auf „Akku schwach“: nicht ausfuehren.
    b = _senden(client, "aktion-0002", "sache", id=s["id"], felder={"notes": "Koffer fehlt"},
                vorher={"notes": None})
    assert b["status"] == "klaeren" and b["antwort"]["art"] == "konflikt"
    assert b["antwort"]["unterschiede"]["notes"] == {"vorher": None, "jetzt": "Akku schwach"}
    assert client.get(f"/api/electronics/{s['id']}").json()["notes"] == "Akku schwach"

    r = client.post("/api/schritte/aktion-0002/antwort", json={"felder": {"trotzdem": True}})
    assert r.status_code == 200 and r.json()["status"] == "erledigt", r.text
    assert client.get(f"/api/electronics/{s['id']}").json()["notes"] == "Koffer fehlt"


def test_nur_die_eigenen_felder_zaehlen(client):
    """Ein anderes Feld hat sich geaendert (z. B. Marktdienst-Abgleich): kein Konflikt."""
    s = _sache(client)
    client.put(f"/api/electronics/{s['id']}", json={"brand": "Bosch"})
    a = _senden(client, "aktion-0001", "sache", id=s["id"], felder={"notes": "ok"},
                vorher={"notes": None})
    assert a["status"] == "erledigt"


def test_ausbuchen_einzeln_und_konflikt_bei_anderer_menge(client):
    p = _posten(client, 3)
    client.post("/api/stock/consume", json={"product_id": p["product_id"], "amount": 1, "unit": "piece"})
    a = _senden(client, "aktion-0001", "ausbuchen", posten_ids=[p["id"]], reason="verbraucht",
                vorher={str(p["id"]): 3})
    assert a["status"] == "klaeren" and a["antwort"]["unterschiede"][str(p["id"])]["jetzt"] == 2
    r = client.post("/api/schritte/aktion-0001/antwort", json={"felder": {"trotzdem": True}})
    assert r.json()["status"] == "erledigt", r.text
    assert client.get(f"/api/stock/{p['id']}").json()["quantity"] == 0


def test_ausbuchen_prueft_die_menge_unter_der_sperre(client, monkeypatch):
    """Zwischen Pruefung und Buchung aendert sich die Menge: Konflikt, keine Buchung."""
    from contextlib import contextmanager

    from app.services import schritt_aktionen

    p = _posten(client, 3)
    echt = schritt_aktionen.begin_immediate

    @contextmanager
    def dazwischen(db):
        # Eine andere Buchung kommt der Sperre zuvor.
        client.post("/api/stock/consume", json={"product_id": p["product_id"], "amount": 1, "unit": "piece"})
        with echt(db):
            yield

    monkeypatch.setattr(schritt_aktionen, "begin_immediate", dazwischen)
    a = _senden(client, "aktion-0001", "ausbuchen", posten_ids=[p["id"]], reason="verbraucht",
                vorher={str(p["id"]): 3})
    assert a["status"] == "klaeren" and a["antwort"]["unterschiede"][str(p["id"])]["jetzt"] == 2
    monkeypatch.setattr(schritt_aktionen, "begin_immediate", echt)
    assert client.get(f"/api/stock/{p['id']}").json()["quantity"] == 2


def test_verbrauchen_genau_einmal(client):
    p = _posten(client, 3)
    for _ in range(2):
        _senden(client, "aktion-0001", "verbrauchen",
                felder={"product_id": p["product_id"], "amount": 1, "unit": "piece"})
    assert client.get(f"/api/stock/{p['id']}").json()["quantity"] == 2


def test_aktion_wartet_auf_einbuchen_aus_dem_keller(client):
    """Im Keller eingebucht (Rueckfrage offen) und gleich beschriftet: wartet, dann folgt."""
    e = _senden(client, "schritt-0001", "einbuchen", bereich="technik", code="SN-1")
    assert e["status"] == "klaeren"
    a = _senden(client, "aktion-0001", "sache", schritt="schritt-0001", felder={"notes": "vom Keller"})
    assert a["status"] == "wartet"

    r = client.post("/api/schritte/schritt-0001/antwort", json={"felder": {"name": "Router"}})
    assert r.json()["status"] == "erledigt", r.text
    nachher = client.get("/api/schritte/aktion-0001").json()
    assert nachher["status"] == "erledigt"
    sache = r.json()["antwort"]["sache"]
    assert client.get(f"/api/electronics/{sache['id']}").json()["notes"] == "vom Keller"


def test_verworfenes_einbuchen_laesst_aktion_scheitern(client):
    _senden(client, "schritt-0001", "einbuchen", bereich="technik", code="SN-1")
    _senden(client, "aktion-0001", "abgang", schritt="schritt-0001", felder={"abgang": "weg"})
    client.post("/api/schritte/schritt-0001/verwerfen")
    a = client.get("/api/schritte/aktion-0001").json()
    assert a["status"] == "fehler" and "nie gebucht" in a["meldung"]


def test_foto_offline_und_nicht_in_der_datenbank(client, foto_ablage):
    s = _sache(client)
    a = _senden(client, "aktion-0001", "foto", id=s["id"], felder={"platz": "hinten"},
                jpeg=base64.b64encode(JPEG).decode())
    assert a["status"] == "erledigt", a
    assert "jpeg" not in a["anfrage"]
    hinten = [b for b in a["antwort"]["sache"]["bilder"] if b["platz"] == "hinten"][0]
    assert (foto_ablage / hinten["datei"]).is_file()
    r = client.get(f"/api/sachen/{s['id']}/foto", params={"platz": "hinten"})
    assert r.content == JPEG

    weg = _senden(client, "aktion-0002", "foto_weg", id=s["id"], felder={"platz": "hinten"})
    assert weg["status"] == "erledigt"
    assert not (foto_ablage / hinten["datei"]).exists()


def test_kaputtes_foto_ist_fehler_ohne_daten(client, foto_ablage):
    s = _sache(client)
    a = _senden(client, "aktion-0001", "foto", id=s["id"], felder={"platz": "vorne"}, jpeg="kein-base64!")
    assert a["status"] == "fehler" and "jpeg" not in a["anfrage"]


def test_produkt_neu_und_mindestbestand_am_neuen(client):
    a = _senden(client, "aktion-0001", "produkt_neu", felder={"name": "Reis", "default_unit": "g"})
    assert a["status"] == "erledigt"
    b = _senden(client, "aktion-0002", "produkt", schritt="aktion-0001",
                felder={"min_stock": 500, "min_stock_unit": "g"}, vorher={"min_stock": None})
    assert b["status"] == "erledigt", b
    assert client.get(f"/api/products/{a['antwort']['produkt']['id']}").json()["min_stock"] == 500


def test_abgang_und_vermisst(client):
    s = _sache(client)
    v = _senden(client, "aktion-0001", "sache", id=s["id"], felder={"verbleib": "vermisst"},
                vorher={"verbleib": s["verbleib"]})
    assert v["status"] == "erledigt" and v["antwort"]["sache"]["verbleib"] == "vermisst"
    a = _senden(client, "aktion-0002", "abgang", id=s["id"], felder={"abgang": "weg"})
    assert a["status"] == "erledigt"
    assert client.get(f"/api/electronics/{s['id']}").json()["abgang"] == "weg"


def test_posten_korrigieren_mit_konflikt(client):
    p = _posten(client, 3)
    a = _senden(client, "aktion-0001", "posten", id=p["id"], felder={"quantity": 4}, vorher={"quantity": 3})
    assert a["status"] == "erledigt" and a["antwort"]["posten"]["quantity"] == 4
    b = _senden(client, "aktion-0002", "posten", id=p["id"], felder={"quantity": 5}, vorher={"quantity": 3})
    assert b["status"] == "klaeren"


def test_marktdienst_weg_ist_spaeter(client):
    """Marktdienst nicht erreichbar: 503, nichts gespeichert, die App sendet spaeter."""
    from app.domain import DomainError

    s = _sache(client)
    with patch("app.services.verkaufsstelle.uebergeben",
               side_effect=DomainError("Marktdienst ist gerade nicht erreichbar.", {"spaeter": True})):
        r = client.post("/api/schritte", json={"schluessel": "aktion-0001", "art": "marktdienst",
                                               "anfrage": {"id": s["id"], "felder": {"uebergeben": True}}})
    assert r.status_code == 503
    assert client.get("/api/schritte/aktion-0001").status_code == 422


def test_wieder_ungeoeffnet_loescht_opened_at(client):
    """Die App schickt `opened_at: null` ausdruecklich: das heisst „doch ungeoeffnet“."""
    p = _posten(client, 3)
    a = _senden(client, "aktion-0001", "posten", id=p["id"], felder={"opened_at": "2026-11-10"},
                vorher={"opened_at": None})
    assert a["status"] == "erledigt" and a["antwort"]["posten"]["opened_at"] == "2026-11-10"
    b = _senden(client, "aktion-0002", "posten", id=p["id"], felder={"opened_at": None},
                vorher={"opened_at": "2026-11-10"})
    assert b["status"] == "erledigt", b
    assert client.get(f"/api/stock/{p['id']}").json()["opened_at"] is None


def _platz(client, name, art, eltern_id=None, **mehr):
    r = client.post("/api/plaetze", json={"name": name, "art": art, "eltern_id": eltern_id, **mehr})
    assert r.status_code == 201, r.text
    return r.json()


def test_platz_umbenennen_umziehen_genau_einmal_und_konflikt(client):
    keller = _platz(client, "Keller", "raum")
    flur = _platz(client, "Flur", "raum")
    kiste = _platz(client, "Kiste Winter", "kiste", keller["id"])
    a = _senden(client, "aktion-0001", "platz", id=kiste["id"],
                felder={"name": "Kiste Sommer", "eltern_id": flur["id"]},
                vorher={"name": "Kiste Winter", "eltern_id": keller["id"]})
    assert a["status"] == "erledigt", a
    assert a["antwort"]["platz"]["pfad"] == "Flur › Kiste Sommer"
    # Zweites Senden: dieselbe Antwort, kein zweiter Verlauf.
    assert _senden(client, "aktion-0001", "platz", id=kiste["id"], felder={"name": "x"})["antwort"] == a["antwort"]
    # Das Telefon sah noch den alten Namen: nicht ausfuehren.
    b = _senden(client, "aktion-0002", "platz", id=kiste["id"], felder={"name": "Kiste Herbst"},
                vorher={"name": "Kiste Winter"})
    assert b["status"] == "klaeren" and b["antwort"]["unterschiede"]["name"]["jetzt"] == "Kiste Sommer"
    assert client.get(f"/api/plaetze/{kiste['id']}").json()["platz"]["name"] == "Kiste Sommer"


def test_platz_kiste_inhalt_und_bereich_leeren(client):
    keller = _platz(client, "Keller", "raum")
    kiste = _platz(client, "Kiste", "kiste", keller["id"], bereich="kleidung", inhalt="Jacken")
    a = _senden(client, "aktion-0001", "platz", id=kiste["id"], felder={"inhalt": "Schals", "bereich": None})
    assert a["status"] == "erledigt", a
    p = a["antwort"]["platz"]
    assert p["inhalt"] == "Schals" and p["bereich"] is None


def test_platz_umzug_nach_regel_des_dienstes(client):
    keller = _platz(client, "Keller", "raum")
    regal = _platz(client, "Regal", "regal", keller["id"])
    fach = _platz(client, "Fach 1", "fach", regal["id"])
    # Ein Fach steht nur in einem Regal: der Raum als Ziel wird abgelehnt.
    a = _senden(client, "aktion-0001", "platz", id=fach["id"], felder={"eltern_id": keller["id"]})
    assert a["status"] == "fehler" and "Regal" in a["meldung"]
    assert client.get(f"/api/plaetze/{fach['id']}").json()["platz"]["eltern_id"] == regal["id"]


def test_platz_weg_nur_wenn_leer(client):
    keller = _platz(client, "Keller", "raum")
    regal = _platz(client, "Regal", "regal", keller["id"])
    a = _senden(client, "aktion-0001", "platz_weg", id=keller["id"])
    assert a["status"] == "fehler" and "nicht leer" in a["meldung"]
    b = _senden(client, "aktion-0002", "platz_weg", id=regal["id"], vorher={"name": "Regal"})
    assert b["status"] == "erledigt" and b["antwort"]["platz"]["kennung"] == regal["kennung"]
    assert client.get(f"/api/plaetze/{regal['id']}").status_code == 422


def test_platz_aus_dem_keller_umbenennen(client):
    """Ein im Keller benanntes Fach (`platz_neu`) laesst sich ueber seinen Schritt aendern."""
    keller = _platz(client, "Keller", "raum")
    regal = _platz(client, "Regal", "regal", keller["id"])
    a = _senden(client, "aktion-0001", "platz_neu",
                felder={"name": "Fach oben", "art": "fach", "eltern_id": regal["id"], "gilt_angebrochen": True})
    assert a["status"] == "erledigt" and a["antwort"]["platz"]["gilt_angebrochen"] is True
    b = _senden(client, "aktion-0002", "platz", schritt="aktion-0001", felder={"name": "Fach unten"})
    assert b["status"] == "erledigt" and b["antwort"]["platz"]["name"] == "Fach unten"


def test_inventur_aus_dem_postausgang_genau_einmal(client):
    """Inventur je Fach aus der App (seit 2026-11-20): Abweichungen auf die Liste, ein zweites Senden zaehlt nicht neu."""
    keller = _platz(client, "Keller", "raum")
    regal = _platz(client, "Regal", "regal", keller["id"])
    fach = _senden(client, "aktion-0101", "platz_neu",
                   felder={"name": "Fach Inventur", "art": "fach", "eltern_id": regal["id"]})
    mehl = client.post("/api/products", json={"name": "Mehl", "default_unit": "g"}).json()["id"]
    posten = client.post("/api/stock", json={"product_id": mehl, "quantity": 1000, "unit": "g",
                                             "platz_id": fach["antwort"]["platz"]["id"]}).json()

    a = _senden(client, "aktion-0102", "inventur", schritt="aktion-0101",
                felder={"stuecke": ["S-UNBEKANNT-9"], "posten": [{"id": posten["id"], "menge": 600}]})
    assert a["status"] == "erledigt", a
    assert a["antwort"]["inventur"]["abweichungen"] == 2
    assert a["antwort"]["inventur"]["offen"] == 1  # menge offen, unbekannt nur Hinweis
    nochmal = _senden(client, "aktion-0102", "inventur", schritt="aktion-0101", felder={})
    assert nochmal["antwort"]["inventur"]["id"] == a["antwort"]["inventur"]["id"]
    # Nichts gebucht: der Posten steht weiter auf 1000, bis die Abweichung uebernommen wird.
    assert client.get(f"/api/stock/{posten['id']}").json()["quantity"] == 1000

    # Eine zweite Inventur am selben Fach ist eine fachliche Ablehnung, kein Wiederholen.
    b = _senden(client, "aktion-0103", "inventur", schritt="aktion-0101", felder={})
    assert b["status"] == "fehler" and "offen" in (b["meldung"] or "")


def test_inventur_mehrere_faecher_mit_fach_aus_dem_keller(client):
    """Ein Gang ueber zwei Faecher, eines davon erst im Keller benannt (Nummer aus dem Schritt)."""
    keller = _platz(client, "Keller", "raum")
    regal = _platz(client, "Regal", "regal", keller["id"])
    alt = _platz(client, "Fach alt", "fach", regal["id"])
    _senden(client, "aktion-0201", "platz_neu", felder={"name": "Fach neu", "art": "fach", "eltern_id": regal["id"]})
    a = _senden(client, "aktion-0202", "inventur", id=regal["id"],
                felder={"faecher": [{"platz_id": alt["id"], "stuecke": ["S-UNBEKANNT-1"]},
                                    {"schritt": "aktion-0201", "stuecke": []}]})
    assert a["status"] == "erledigt", a
    inv = client.get(f"/api/inventur/{a['antwort']['inventur']['id']}").json()
    assert inv["faecher"] == 2 and inv["abweichungen"][0]["fach_id"] == alt["id"]


def test_produkt_foto_offline(client, foto_ablage):
    """Foto je Produkt (0022) aus dem Postausgang, das neuere gewinnt, Loeschen nimmt die Datei mit."""
    pid = client.post("/api/products", json={"name": "Reis", "default_unit": "g"}).json()["id"]
    a = _senden(client, "aktion-0301", "produkt_foto", id=pid, jpeg=base64.b64encode(JPEG).decode())
    assert a["status"] == "erledigt", a
    assert "jpeg" not in a["anfrage"]
    name = a["antwort"]["produkt"]["foto"]
    assert name.startswith(f"produkt-{pid}-") and (foto_ablage / name).is_file()
    assert client.get(f"/api/products/{pid}/foto").content == JPEG
    weg = _senden(client, "aktion-0302", "produkt_foto_weg", id=pid)
    assert weg["status"] == "erledigt" and weg["antwort"]["produkt"]["foto"] is None
    assert not (foto_ablage / name).exists()
    assert client.get(f"/api/products/{pid}/foto").status_code == 422


def test_verkaufen_aus_dem_shopfloor_der_app(client):
    """Schritt `verkaufen` wie der Web-Knopf: ohne Marktdienst nur der Entscheid, genau einmal."""
    s = _sache(client)
    a = _senden(client, "aktion-0001", "verkaufen", id=s["id"])
    assert a["status"] == "erledigt", a
    assert a["antwort"]["sache"]["sell_decision"] == "verkaufen"
    b = _senden(client, "aktion-0001", "verkaufen", id=s["id"])
    assert b["status"] == "erledigt"
    assert client.get(f"/api/electronics/{s['id']}").json()["sell_decision"] == "verkaufen"


def test_werkstatt_einbuchen_aendern_loeschen_aus_der_app(client):
    """Werkstatt aus dem Keller (seit 2026-11-23): jeder Schritt genau einmal, ein
    Name im selben Fach entsteht nicht doppelt, Aendern prueft `vorher`."""
    fach = client.post("/api/plaetze", json={"name": "Werkstatt", "art": "raum"}).json()
    a = _senden(client, "werkstatt-0001", "werkstatt",
                felder={"platz_kennung": fach["kennung"], "namen": ["Schrauben M6", "Duebel 8"]})
    assert a["status"] == "erledigt", a
    assert [d["name"] for d in a["antwort"]["werkstatt"]["neu"]] == ["Schrauben M6", "Duebel 8"]
    # Zweites Senden: nichts doppelt.
    assert _senden(client, "werkstatt-0001", "werkstatt",
                   felder={"platz_kennung": fach["kennung"], "namen": ["Schrauben M6"]})["antwort"] == a["antwort"]
    b = _senden(client, "werkstatt-0002", "werkstatt", felder={"platz_id": fach["id"], "namen": ["schrauben m6"]})
    assert b["antwort"]["werkstatt"]["schon_da"] == ["schrauben m6"]
    assert client.get("/api/werkstatt").json()["anzahl"] == 2

    ding = a["antwort"]["werkstatt"]["neu"][0]
    # Das Telefon sah einen anderen Namen: Konflikt, nichts geaendert.
    k = _senden(client, "werkstatt-0003", "werkstatt_ding", id=ding["id"], felder={"name": "Schrauben M8"},
                vorher={"name": "Schrauben M5"})
    assert k["status"] == "klaeren", k
    r = _senden(client, "werkstatt-0004", "werkstatt_ding", id=ding["id"], felder={"name": "Schrauben M8"},
                vorher={"name": "Schrauben M6"})
    assert r["antwort"]["ding"]["name"] == "Schrauben M8"
    w = _senden(client, "werkstatt-0005", "werkstatt_weg", id=ding["id"], vorher={"name": "Schrauben M8"})
    assert w["status"] == "erledigt", w
    assert client.get("/api/werkstatt").json()["anzahl"] == 1


def test_werkstatt_wartet_auf_fach_aus_dem_keller(client):
    """Ein im Keller benanntes Fach: der Werkstatt-Schritt nimmt dessen Nummer."""
    r = client.post("/api/plaetze/reservieren", json={"anzahl": 1})
    assert r.status_code in (200, 201), r.text
    kennung = r.json()[0]
    p = _senden(client, "fach-0001", "platz_neu", felder={"name": "Keller", "art": "raum", "kennung": kennung})
    assert p["status"] == "erledigt", p
    a = _senden(client, "werkstatt-0101", "werkstatt", felder={"platz_schritt": "fach-0001", "namen": ["Kabelbinder"]})
    assert a["status"] == "erledigt", a
    assert a["antwort"]["werkstatt"]["neu"][0]["platz_id"] == p["antwort"]["platz"]["id"]


def test_lagern_auswahl_aus_der_app_genau_einmal_und_alles_oder_nichts(client):
    """Shopfloor-Auswahl aus dem Postausgang (seit 2026-12-06): bucht einmal, die
    Zeilen tragen den Stand davor fuers Zuruecknehmen, eine veraltete Auswahl
    bucht nichts und landet als Fehler, nicht als Teilbuchung."""
    fach = client.post("/api/plaetze", json={"name": "Keller", "art": "raum"}).json()
    s = _sache(client)
    p = _posten(client)
    a = _senden(client, "auswahl-0001", "lagern_auswahl",
                felder={"platz_id": fach["id"], "posten": [p["id"]], "sachen": [s["id"]]})
    assert a["status"] == "erledigt", a
    zeilen = a["antwort"]["zeilen"]
    assert [z["ding"]["platz_id"] for z in zeilen] == [fach["id"], fach["id"]]
    assert zeilen[1]["vorher_verbleib"] == "shopfloor"
    assert a["antwort"]["platz"]["id"] == fach["id"]
    # Zweites Senden: dieselbe Antwort, nichts doppelt.
    assert _senden(client, "auswahl-0001", "lagern_auswahl",
                   felder={"platz_id": fach["id"], "sachen": [s["id"]]})["antwort"] == a["antwort"]
    assert client.get("/api/shopfloor").json()["anzahl"] == 0

    # Die Sache liegt schon: ein zweites Geraet mit alter Liste bucht nichts.
    s2 = _sache(client, "Kamera")
    r = client.post("/api/schritte", json={"schluessel": "auswahl-0002", "art": "lagern_auswahl",
                                           "anfrage": {"felder": {"platz_id": fach["id"], "sachen": [s["id"], s2["id"]]}}})
    assert r.json()["status"] == "fehler", r.text
    assert client.get(f"/api/electronics/{s2['id']}").json()["verbleib"] == "shopfloor"


def test_lagern_auswahl_in_ein_fach_aus_dem_keller(client):
    kennung = client.post("/api/plaetze/reservieren", json={"anzahl": 1}).json()[0]
    f = _senden(client, "fach-0201", "platz_neu", felder={"name": "Regal", "art": "raum", "kennung": kennung})
    s = _sache(client)
    a = _senden(client, "auswahl-0201", "lagern_auswahl", felder={"platz_schritt": "fach-0201", "sachen": [s["id"]]})
    assert a["status"] == "erledigt", a
    assert a["antwort"]["zeilen"][0]["ding"]["platz_id"] == f["antwort"]["platz"]["id"]
