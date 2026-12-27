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


def test_quelle_gestoert_bucht_sofort_mit_platzhalter(client, katalog):
    """Owner 2026-12-13: Hunderte DVDs am Stueck, gedrosselt heisst nicht anhalten.
    Die Disc wird gebucht, nichts muss spaeter aus dem Stapel gesucht werden."""
    from app.services import medien
    with _upc("fehler"):
        erg = _ein(client, code=EAN)
    assert erg["art"] == "neu" and erg["titel_offen"] is True and not erg["konvolut"]
    assert erg["sache"]["name"] == medien.disc_platzhalter(EAN)
    # Nichts gemerkt: der Nachtrag fragt spaeter noch einmal.
    with _upc("fehler"):
        zweite = _ein(client, code=EAN)
    assert zweite["art"] == "bekannt"
    with _upc("fehler"):
        zweite = _ein(client, code=EAN, bestaetigt=True)
    assert zweite["art"] == "neu" and zweite["sache"]["name"] == medien.disc_platzhalter(EAN), \
        "ein zweites Stueck zur Platzhalter-Disc bleibt Platzhalter, statt nach dem Titel zu fragen"


def _nachtrag(db_session):
    from app.services import medien
    medien._DISC_ERLEDIGT.clear()
    return medien.titel_nachtragen(db_session)


def _platzhalter(client):
    with _upc("fehler"):
        return _ein(client, code=EAN)["sache"]["id"]


def _sache(db_session, sid):
    from app.models import Sache
    db_session.expire_all()
    return db_session.get(Sache, sid)


def test_nachtrag_bucht_das_eindeutige_werk(client, katalog, db_session):
    sid = _platzhalter(client)
    with _upc("gefunden", "Nachtfalke", 1995) as upc:
        assert _nachtrag(db_session) == 1
    s = _sache(db_session, sid)
    assert s.name == "Nachtfalke" and s.titel_id is not None
    assert upc.await_args.kwargs.get("lauf") is False, "der Nachtrag laesst dem Lauf Vorrang"
    # Gelernt: der naechste Scan desselben Strichcodes fragt niemanden mehr.
    assert erkennung._aus_tabelle(db_session, EAN).tt == "tt9000001"


def test_nachtrag_mehrdeutig_macht_den_namen_lesbar(client, katalog, db_session):
    katalog.werke["tt9999001"] = {"titel": "Nachtfalke", "typ": "Film", "jahr": "1986"}
    sid = _platzhalter(client)
    with _upc("gefunden", "Nachtfalke"):
        assert _nachtrag(db_session) == 0
    s = _sache(db_session, sid)
    assert s.name == "Nachtfalke" and s.titel_huelle == "Nachtfalke" and s.titel_id is None


def test_nachtrag_unbekannt_fragt_nie_wieder(client, katalog, db_session):
    from app.services import medien
    sid = _platzhalter(client)
    with _upc("unbekannt") as upc:
        _nachtrag(db_session)
        _nachtrag(db_session)
    assert upc.await_count == 1
    assert _sache(db_session, sid).name == medien.disc_platzhalter(EAN)


def test_nachtrag_gedrosselt_laesst_die_disc_stehen(client, katalog, db_session):
    from app.services import medien
    sid = _platzhalter(client)
    with _upc("fehler"):
        assert _nachtrag(db_session) == 0
    assert _sache(db_session, sid).name == medien.disc_platzhalter(EAN)
    with _upc("gefunden", "Nachtfalke", 1995):
        assert _nachtrag(db_session) == 1, "beim naechsten Takt geht es weiter"


def test_drossel_sechs_je_minute_und_reset_aus_dem_kopf(monkeypatch):
    from app.services import barcode
    d = barcode.UpcDrossel()
    jetzt = [1000.0]
    monkeypatch.setattr(barcode.time, "time", lambda: jetzt[0])
    assert all(d.nehmen() for _ in range(6))
    assert not d.nehmen(), "die siebte Abfrage in der Minute geht gar nicht erst raus"
    jetzt[0] += 61
    assert d.nehmen()
    d.antwort(200, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(jetzt[0] + 3600)})
    jetzt[0] += 120
    assert not d.nehmen(), "Tageskontingent leer: gesperrt bis zum Reset"
    jetzt[0] += 3600
    assert d.nehmen()
    d.antwort(429, {})
    assert not d.nehmen()


def test_drossel_hintergrund_wartet_auf_ruhe_im_lauf(monkeypatch):
    from app.services import barcode
    d = barcode.UpcDrossel()
    jetzt = [1000.0]
    monkeypatch.setattr(barcode.time, "time", lambda: jetzt[0])
    assert d.nehmen(lauf=True)
    assert not d.nehmen(lauf=False), "gerade wird gescannt"
    jetzt[0] += d.LAUF_RUHE_SEC + 1
    assert d.nehmen(lauf=False)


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


def test_titel_fehlt_liste_und_titel_aendern_lernt_den_strichcode(client, katalog, db_session):
    """Owner 2026-12-13 am Schreibtisch,
    ohne die Disc aus dem Stapel zu suchen."""
    sid = _platzhalter(client)
    with _upc("gefunden", "Nachtfalke", 1995):
        _ein(client, code="4000000000020", name="Drei Nachbarn und ein Hund")
    offen = client.get("/api/electronics", params={"bereich": "medien", "titel_offen": True}).json()["items"]
    assert [s["id"] for s in offen] == [sid]
    r = client.post(f"/api/electronics/{sid}/titel", json={"tt": "tt9000001"})
    assert r.status_code == 200 and r.json()["name"] == "Nachtfalke"
    assert client.get("/api/electronics", params={"bereich": "medien", "titel_offen": True}).json()["items"] == []
    assert erkennung._aus_tabelle(db_session, EAN).tt == "tt9000001"
