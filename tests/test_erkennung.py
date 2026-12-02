"""Filme am Strichcode erkennen (Owner 2026-11-11).

Jeder Test haelt einen Entscheid fest: ein eindeutiges Werk wird ohne
Rueckfrage gebucht, mehrere Werke gehen nach Klaeren, eine Disc, die keine Quelle
kennt, wird nicht erfasst (Konvolutkarton), und kein Strichcode geht zweimal nach
draussen.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.services import erkennung
from tests.test_filme_medien import _ein, _kein_upcitemdb, katalog  # noqa: F401 - Fixtures

EAN = "4000000000013"


@pytest.fixture(autouse=True)
def _frischer_abgleich():
    erkennung._letzter_abgleich.clear()
    yield


def _upc(stand, name=None, jahr=None):
    treffer = {"barcode": EAN, "name": name, "jahr": jahr} if name else None
    return patch("app.services.barcode.BarcodeService.film_nachschlagen",
                 new=AsyncMock(return_value=(stand, treffer)))


def test_eindeutiges_werk_wird_ohne_rueckfrage_gebucht(client, katalog):
    with _upc("gefunden", "Nachtfalke", 1995) as upc:
        erg = _ein(client, code=EAN)
    assert erg["art"] == "neu" and erg["sache"]["name"] == "Nachtfalke"
    assert upc.await_count == 1
    # Gelernt: der zweite Scan fragt niemanden mehr, er ist ein zweites Stueck.
    with _upc("fehler") as upc:
        assert _ein(client, code=EAN)["art"] == "bekannt"
    assert upc.await_count == 0
    codes = client.get("/api/offline/strichcodes").json()
    assert codes == [{"code": EAN, "tt": "tt9000001", "titel": "Nachtfalke", "jahr": 1995}]


def test_strichcode_aus_medien_braucht_keine_fremde_quelle(client, katalog):
    katalog.strichcodes = [{"code": EAN, "tt": "tt9000001", "titel": "Nachtfalke", "jahr": "1995"}]
    with _upc("fehler") as upc:
        erg = _ein(client, code=EAN)
    assert erg["art"] == "neu" and erg["sache"]["name"] == "Nachtfalke"
    assert upc.await_count == 0


def test_unbekannt_wird_nicht_erfasst_und_nie_wieder_gefragt(client, katalog):
    with _upc("unbekannt") as upc:
        erg = _ein(client, code=EAN)
        assert erg["art"] == "name_fehlt" and erg["konvolut"] is True and "Konvolutkarton" in erg["hinweis"]
        _ein(client, code=EAN)
    assert upc.await_count == 1
    assert client.get("/api/electronics", params={"bereich": "medien"}).json()["items"] == []


def test_mehrere_werke_gehen_nach_klaeren_mit_vorschlag(client, katalog):
    katalog.werke["tt9999001"] = {"titel": "Nachtfalke", "typ": "Film", "jahr": "1986"}
    with _upc("gefunden", "Nachtfalke") as upc:
        erg = _ein(client, code=EAN)
    assert erg["art"] == "name_fehlt" and not erg["konvolut"]
    assert erg["vorschlag"]["name"] == "Nachtfalke"
    assert upc.await_count == 1, "der Vorschlag kommt aus der Erkennung, nicht aus einer zweiten Abfrage"


def test_das_jahr_entscheidet_zwischen_original_und_remake(client, katalog):
    katalog.werke["tt9999001"] = {"titel": "Nachtfalke", "typ": "Film", "jahr": "1986"}
    with _upc("gefunden", "Nachtfalke", 1995):
        erg = _ein(client, code=EAN)
    assert erg["art"] == "neu" and erg["sache"]["name"] == "Nachtfalke"


def test_quelle_gestoert_ist_weder_erkannt_noch_konvolut(client, katalog):
    with _upc("fehler"):
        erg = _ein(client, code=EAN)
    assert erg["art"] == "name_fehlt" and not erg["konvolut"]
    # Nichts gemerkt: beim naechsten Scan wird wieder gefragt.
    with _upc("unbekannt") as upc:
        _ein(client, code=EAN)
    assert upc.await_count == 1


def test_mit_namen_oder_isbn_keine_erkennung(client, katalog):
    with _upc("gefunden", "Nachtfalke", 1995) as upc:
        _ein(client, code=EAN, name="Drei Nachbarn und ein Hund")
        _ein(client, code="9783000000010")
    assert upc.await_count == 0


def test_werke_fuers_telefon_mit_etag(client, katalog, monkeypatch):
    from app.services import medien
    monkeypatch.setattr(medien, "werke_abzug", lambda etag: (304, b"", '"abc"') if etag == '"abc"'
                        else (200, b"\x1f\x8bgz", '"abc"'))
    r = client.get("/api/offline/werke")
    assert r.status_code == 200 and r.headers["etag"] == '"abc"' and r.content == b"\x1f\x8bgz"
    assert client.get("/api/offline/werke", headers={"If-None-Match": '"abc"'}).status_code == 304


@pytest.mark.parametrize("haendler, werk", [
    ("The Edge of the Lake", ("tt9000002", "Edge of the Lake", "2000")),
    ("Der Hut Des Lotsen - Der Hut Des Lotsen", ("tt9000003", "Der Hut des Lotsen", "2001")),
    ("Sie Kommt Einfach Nicht Zurueck - (german Import) (uk Import)",
     ("tt9000004", "Sie kommt einfach nicht zurueck", "2009")),
    ("Ein Sommer, Oder: Der Tag Am Grauen Meer By Chr...",
     ("tt9000005", "Ein Sommer oder: Der Tag am grauen Meer", "2002")),
])
def test_haendlertitel_vom_12_11_finden_ihr_werk(client, katalog, haendler, werk):
    """Owner 2026-11-12: „Film muss richtig erkannt werden“. Alle vier kannte
    UPCitemdb, keiner fand sein Werk, weil nur der wortgleiche Titel zaehlte."""
    tt, titel, jahr = werk
    katalog.werke[tt] = {"titel": titel, "typ": "Film", "jahr": jahr}
    with _upc("gefunden", haendler):
        erg = _ein(client, code=EAN)
    assert erg["art"] == "neu" and erg["sache"]["name"] == titel


def test_ein_teil_des_titels_bucht_nie_einen_anderen_film(client, katalog):
    katalog.werke["tt9000006"] = {"titel": "Sternenwind", "typ": "Film", "jahr": "1977"}
    with _upc("gefunden", "Sternenwind - Episode I"):
        erg = _ein(client, code=EAN)
    assert erg["art"] == "name_fehlt" and erg["vorschlag"]["name"] == "Sternenwind - Episode I"
