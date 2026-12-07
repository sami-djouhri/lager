"""Einscannen, Einbuchen, Einlagern schneller (Owner 2026-11-13, Runde L).

Jeder Test haelt einen Entscheid fest: Staffel, Edition und Discs kommen
aus dem Haendlertitel, ohne dass dafuer jemand gefragt wird; leere Fach-Etiketten
werden vorab reserviert und beim ersten Scan benannt, auch im Keller.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.services import erkennung
from app.services.barcode import angaben_aus_haendlertitel, medium_aus_haendlertitel
from tests.test_filme_medien import _ein, _kein_upcitemdb, katalog  # noqa: F401 - Fixtures

EAN = "4000000000013"


@pytest.fixture(autouse=True)
def _frischer_abgleich():
    erkennung._letzter_abgleich.clear()
    yield


def _upc(name, roh, jahr=None):
    treffer = {"barcode": EAN, "name": name, "roh": roh, "jahr": jahr}
    return patch("app.services.barcode.BarcodeService.film_nachschlagen",
                 new=AsyncMock(return_value=("gefunden", treffer)))


def _senden(client, schluessel, art, **anfrage):
    r = client.post("/api/schritte", json={"schluessel": schluessel, "art": art, "anfrage": anfrage,
                                           "gescannt_am": "2026-11-13T19:00:00Z"})
    assert r.status_code == 200, r.text
    return r.json()


def _platz(client, name, art, eltern=None, **mehr):
    r = client.post("/api/plaetze", json={"name": name, "art": art, "eltern_id": eltern, **mehr})
    assert r.status_code == 201, r.text
    return r.json()


# --- Haendlertitel ---------------------------------------------------------

@pytest.mark.parametrize("roh, soll", [
    ("Breaking Bad - Staffel 2 [4 DVDs]", {"teil": "Staffel 2", "discs": 4}),
    ("Gladiator (Extended Edition, 2 Discs)", {"edition": "Extended Edition", "discs": 2}),
    ("Herr der Ringe 2-Disc Set Steelbook", {"edition": "Steelbook", "discs": 2}),
    ("Matrix Doppel-DVD", {"discs": 2}),
    ("Season 1-3 Box 12 Discs", {"teil": "Staffel 1–3", "discs": 12}),
    # Zahlen im Titel sind keine Discs, ein einzelnes „Edition“ ist keine Edition.
    ("Apollo 13 DVD", {}),
    ("Apollo 13 - DVD", {}),
    ("Ocean's 11 Blu-ray", {}),
    ("Nachtfalke Edition", {}),
    (None, {}),
])
def test_angaben_aus_dem_haendlertitel(roh, soll):
    assert angaben_aus_haendlertitel(roh) == soll


@pytest.mark.parametrize("roh, soll", [
    ("Nachtfalke [Blu-ray]", "Blu-ray"),
    ("Nachtfalke Bluray FSK 12", "Blu-ray"),
    ("Nachtfalke 4K UHD + Blu-ray", "4K UHD"),
    ("Nachtfalke (Ultra HD Blu-ray)", "4K UHD"),
    # Kombipack und reine DVD: nichts vorbelegen, die Vorgabe entscheidet.
    ("Nachtfalke Blu-ray + DVD", None),
    ("Nachtfalke (DVD, 1995)", None),
    ("Nachtfalke", None),
    (None, None),
])
def test_medium_aus_dem_haendlertitel(roh, soll):
    assert medium_aus_haendlertitel(roh) == soll


def test_automatisch_bucht_eine_bluray_als_bluray(client, katalog):
    with _upc("Nachtfalke", "Nachtfalke (2 Discs) [Blu-ray]", 1995):
        s = _ein(client, code=EAN)["sache"]
    assert (s["medium"], s["discs"]) == ("Blu-ray", 2)


def test_gewaehltes_medium_gewinnt_gegen_den_haendlertitel(client, katalog):
    with _upc("Nachtfalke", "Nachtfalke [Blu-ray]", 1995):
        s = _ein(client, code=EAN, medium="DVD")["sache"]
    assert s["medium"] == "DVD"


def test_scan_belegt_staffel_edition_und_discs_vor(client, katalog):
    with _upc("Nachtfalke", "Nachtfalke (Special Edition, 2 Discs) DVD", 1995):
        erg = _ein(client, code=EAN)
    s = erg["sache"]
    assert erg["art"] == "neu" and s["name"] == "Nachtfalke"
    assert (s["edition"], s["discs"]) == ("Special Edition", 2)


def test_angaben_aus_dem_lauf_gewinnen(client, katalog):
    with _upc("Nachtfalke", "Nachtfalke (Special Edition, 2 Discs) DVD", 1995):
        erg = _ein(client, code=EAN, edition="Erstauflage", discs=3)
    assert (erg["sache"]["edition"], erg["sache"]["discs"]) == ("Erstauflage", 3)


def test_zweites_stueck_nutzt_den_gespeicherten_haendlertitel_ohne_neue_abfrage(client, katalog):
    with _upc("Nachtfalke", "Nachtfalke - 2 Discs", 1995):
        _ein(client, code=EAN)
    with patch("app.services.barcode.BarcodeService.film_nachschlagen", new=AsyncMock()) as upc:
        erg = _ein(client, code=EAN, bestaetigt=True)
    assert upc.await_count == 0
    assert erg["art"] == "neu" and erg["sache"]["discs"] == 2


def test_haendlertitel_vom_telefon_wird_gemerkt(client, katalog):
    """Im Keller fragt das Telefon UPCitemdb selbst und schickt den Titel mit."""
    erg = _ein(client, code=EAN, name="Nachtfalke", tt="tt9000001", haendlertitel="Nachtfalke - Staffel 1 [3 DVDs]")
    assert (erg["sache"]["teil"], erg["sache"]["discs"]) == ("Staffel 1", 3)
    z = client.get("/api/offline/strichcodes").json()
    assert [x["code"] for x in z] == [EAN]


# --- Leere Fach-Etiketten --------------------------------------------------

def test_reservierte_kennungen_werden_nie_anders_vergeben(client):
    _platz(client, "Keller", "raum")  # L-001
    r = client.post("/api/plaetze/reservieren", json={"anzahl": 3})
    assert r.status_code == 201 and r.json() == ["L-002", "L-003", "L-004"]
    assert client.get("/api/plaetze/reserviert").json() == ["L-002", "L-003", "L-004"]
    # Ein normal angelegter Platz bekommt die naechste freie Nummer, nicht L-002.
    assert _platz(client, "Dachboden", "raum")["kennung"] == "L-005"


def test_leeres_etikett_wird_beim_ersten_scan_ein_fach(client):
    raum = _platz(client, "Keller", "raum")
    regal = _platz(client, "Regal A", "regal", raum["id"])
    (k,) = client.post("/api/plaetze/reservieren", json={"anzahl": 1}).json()
    fach = _platz(client, "Fach 1", "fach", regal["id"], kennung=k.lower())
    assert fach["kennung"] == k and fach["pfad"] == "Keller › Regal A › Fach 1"
    assert client.get("/api/plaetze/reserviert").json() == []
    # Dieselbe Kennung ein zweites Mal geht nicht.
    r = client.post("/api/plaetze", json={"name": "Fach 2", "art": "fach", "eltern_id": regal["id"], "kennung": k})
    assert r.status_code == 422


def test_nicht_reservierte_kennung_wird_abgelehnt(client):
    raum = _platz(client, "Keller", "raum")
    r = client.post("/api/plaetze", json={"name": "Regal", "art": "regal", "eltern_id": raum["id"], "kennung": "L-099"})
    assert r.status_code == 422 and "nicht als leeres Etikett" in r.text


def test_im_keller_benanntes_fach_und_die_scans_danach(client, katalog):
    """Postausgang: erst platz_neu, dann Scans mit platz_kennung (die Nummer kennt das Telefon nicht)."""
    raum = _platz(client, "Keller", "raum")
    regal = _platz(client, "Regal A", "regal", raum["id"])
    (k,) = client.post("/api/plaetze/reservieren", json={"anzahl": 1}).json()
    neu = _senden(client, "fach-0001", "platz_neu",
                  felder={"name": "Fach 3", "art": "fach", "eltern_id": regal["id"], "kennung": k})
    assert neu["status"] == "erledigt" and neu["antwort"]["platz"]["kennung"] == k
    # Zweites Senden (Verbindung riss nach dem Commit) legt nichts doppelt an.
    assert _senden(client, "fach-0001", "platz_neu", felder={})["status"] == "erledigt"
    scan = _senden(client, "scan-0001", "einbuchen", bereich="medien", code=EAN,
                   name="Nachtfalke", tt="tt9000001", platz_kennung=k)
    s = scan["antwort"]["sache"]
    assert scan["status"] == "erledigt" and s["platz_pfad"] == "Keller › Regal A › Fach 3"
    assert s["verbleib"] == "eingelagert"


def test_fach_im_web_schon_benannt_gilt_als_angelegt(client):
    raum = _platz(client, "Keller", "raum")
    regal = _platz(client, "Regal A", "regal", raum["id"])
    (k,) = client.post("/api/plaetze/reservieren", json={"anzahl": 1}).json()
    _platz(client, "Fach oben", "fach", regal["id"], kennung=k)
    aus = _senden(client, "fach-0002", "platz_neu",
                  felder={"name": "Fach 3", "art": "fach", "eltern_id": regal["id"], "kennung": k})
    assert aus["status"] == "erledigt" and aus["antwort"]["platz"]["name"] == "Fach oben"


def test_unbekanntes_fach_bucht_auf_den_shopfloor_statt_gar_nicht(client, katalog):
    scan = _senden(client, "scan-0002", "einbuchen", bereich="medien", code=EAN,
                   name="Nachtfalke", tt="tt9000001", platz_kennung="L-077")
    assert scan["status"] == "erledigt"
    assert scan["antwort"]["sache"]["verbleib"] == "shopfloor"
    assert "L-077" in scan["antwort"]["hinweis"]
