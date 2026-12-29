"""Filme & Medien (Stufe 5a): Exemplare mit Titel aus medien, Spiegel, Gruende je Bereich.

medien ist hier eine Attrappe (`_ruf` ersetzt): geprueft wird, was das Lager
schickt und wie es mit den Antworten umgeht, nicht medien selbst.
"""

from __future__ import annotations

import re

import pytest

from app.config import settings
from app.domain import DomainError
from app.services import medien

EAN = "4000000000013"


class Attrappe:
    def __init__(self):
        self.katalog = {7: {"id": 7, "titel": "Drei Nachbarn und ein Hund", "medientyp": "Serie"}}
        self.aufrufe: list[tuple[str, str, dict]] = []
        self.aus = False
        self.abgaenge: list[dict] = []
        self.isbn = {"9783000000027": "Das Haus am Fluss"}
        self.gesucht: list[list[str]] = []
        self.bilder: list[tuple[str, str, bytes]] = []
        self.nur_mit_werk = False
        self.werke = {"tt9000001": {"titel": "Nachtfalke", "typ": "Film", "jahr": "1995"}}
        self.strichcodes: list[dict] = []

    def __call__(self, methode, pfad, **kw):
        self.aufrufe.append((methode, pfad, kw))
        if self.aus:
            raise medien.NichtErreichbar("medien ist gerade nicht erreichbar.", {})
        if pfad == "/api/lager/titel" and methode == "GET":
            # Wie medien: jedes Wort der Suche kommt im Titel vor, Satzzeichen zaehlen nicht.
            woerter = re.findall(r"\w+", kw["params"]["q"].lower())

            def passt(titel):
                im_titel = re.findall(r"\w+", titel.lower())
                return all(w in im_titel for w in woerter)
            treffer = [t for t in self.katalog.values() if passt(t["titel"])]
            if kw["params"].get("werke"):
                im_katalog = {t.get("tt") for t in self.katalog.values()}
                treffer += [{"id": None, "tt": tt, "titel": w["titel"], "medientyp": w["typ"], "jahr": w["jahr"]}
                            for tt, w in self.werke.items() if passt(w["titel"]) and tt not in im_katalog]
            return treffer
        if pfad == "/api/lager/titel" and methode == "POST" and kw["json"].get("tt"):
            tt = kw["json"]["tt"]
            for t in self.katalog.values():
                if t.get("tt") == tt:
                    return {**t, "neu": False}
            nr = max(self.katalog) + 1
            self.katalog[nr] = {"id": nr, "tt": tt, "titel": self.werke[tt]["titel"], "medientyp": self.werke[tt]["typ"]}
            return {**self.katalog[nr], "neu": True}
        if pfad == "/api/lager/titel" and methode == "POST":
            name = kw["json"]["titel"]
            if not name and kw["json"].get("isbn"):
                # medien: Katalog, sonst DNB und Open Library; unbekannt = 422
                name = self.isbn.get(kw["json"]["isbn"])
                if name is None:
                    raise DomainError("medien antwortet 422", {"status": 422})
            for t in self.katalog.values():
                if t["titel"].lower() == name.lower():
                    return {**t, "neu": False}
            if self.nur_mit_werk and kw["json"].get("medientyp") not in ("Buch", "Musik", "Spiel"):
                raise DomainError("medien antwortet 422", {"status": 422})
            nr = max(self.katalog) + 1
            self.katalog[nr] = {"id": nr, "titel": name, "medientyp": kw["json"]["medientyp"]}
            return {**self.katalog[nr], "neu": True}
        if pfad == "/api/lager/umhaengen":
            j = kw["json"]
            geloescht = bool(j["aufraeumen"] and j["alt_titel_id"] in self.katalog)
            if geloescht:
                del self.katalog[j["alt_titel_id"]]
            return {"titel": self.katalog[j["titel_id"]]["titel"], "alt_geloescht": geloescht}
        if pfad == "/api/lager/buecher":
            return {"buecher": [{**t, "digital": t.get("digital", False)} for t in self.katalog.values()
                                if t.get("medientyp") == "Buch"]}
        if pfad == "/api/lager/strichcodes":
            return self.strichcodes
        if pfad == "/api/lager/abgaenge":
            return {"abgaenge": self.abgaenge}
        if pfad == "/api/lager/bestand":
            return {"anzahl": len(kw["json"]["stuecke"]), "bilder_gesucht": self.gesucht}
        if pfad == "/api/lager/bild" and methode == "PUT":
            q = kw["params"]
            self.bilder.append((f"{q['kennung']}/{q['platz']}", q["name"], kw["content"]))
            return {"ok": True}
        raise AssertionError(pfad)


@pytest.fixture(autouse=True)
def _kein_upcitemdb():
    """Kein Test fragt UPCitemdb: die Erkennung (seit 2026-11-11) haette es sonst
    bei jedem nackten Disc-Scan getan."""
    from unittest.mock import AsyncMock, patch

    with patch("app.services.barcode.BarcodeService.film_nachschlagen",
               new=AsyncMock(return_value=("unbekannt", None))) as m:
        yield m


@pytest.fixture
def katalog(monkeypatch):
    a = Attrappe()
    monkeypatch.setattr(settings, "MEDIEN_BASE_URL", "http://medien:8000")
    monkeypatch.setattr(settings, "MEDIEN_TOKEN", "probe")
    monkeypatch.setattr(medien, "_ruf", a)
    monkeypatch.setattr(medien, "verbindung", medien.Verbindung())
    # Der Spiegel-Laeufer bleibt in Tests aus; gesendet wird von Hand.
    monkeypatch.setattr(medien, "anstossen", lambda: None)
    monkeypatch.setattr(medien, "starten", lambda: None)
    return a


def _ein(client, **body):
    body.setdefault("bereich", "medien")
    r = client.post("/api/laeufe/einbuchen", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _bereich(client, schluessel):
    return next(b for b in client.get("/api/bereiche").json() if b["schluessel"] == schluessel)


def test_ohne_anbindung_ausgegraut_mit_einem_satz(client):
    b = _bereich(client, "medien")
    assert b["bereit"] is False and "Schlüssel" in b["satz"]["text"]
    r = client.post("/api/laeufe/einbuchen", json={"bereich": "medien", "name": "Marsstaub"})
    assert r.status_code == 422


def test_mit_anbindung_offen(client, katalog):
    b = _bereich(client, "medien")
    assert b["bereit"] is True and b["bauart"] == "exemplar"
    assert [g["schluessel"] for g in b["gruende"]] == ["rippen", "schauen", "verkauf_vorbereiten"]


def test_huelle_mit_staffel_wird_teil_und_titel_aus_medien(client, katalog):
    erg = _ein(client, code=EAN, name="Drei Nachbarn und ein Hund – Staffel 3", medium="DVD",
               medientyp="Serie")
    assert erg["art"] == "neu"
    s = erg["sache"]
    assert s["titel_id"] is not None and s["teil"] == "Staffel 3" and s["medium"] == "DVD"
    assert s["kennung"] == "S-0001" and s["condition"] == "Ungeprüft"
    # Den Titel hat medien zugeordnet bzw. angelegt, nicht das Lager.
    assert ("POST", "/api/lager/titel") in [(m, p) for m, p, _ in katalog.aufrufe]


def test_gewaehlter_katalogtitel(client, katalog):
    erg = _ein(client, titel_id=7, katalogtitel="Drei Nachbarn und ein Hund",
               name="Drei Nachbarn und ein Hund – Staffel 4", medium="Blu-ray")
    # Name = Katalogtitel, die Staffel kommt aus der Huelle.
    assert erg["sache"]["titel_id"] == 7 and erg["sache"]["name"] == "Drei Nachbarn und ein Hund"
    assert erg["sache"]["teil"] == "Staffel 4"
    assert not [p for m, p, _ in katalog.aufrufe if m == "POST"]


def test_unbekannter_strichcode_fragt_nach_dem_titel(client, katalog):
    assert _ein(client, code=EAN)["art"] == "name_fehlt"


def test_zweite_scheibe_desselben_titels_ist_bekannt(client, katalog):
    _ein(client, code=EAN, titel_id=7, name="Drei Nachbarn und ein Hund")
    erg = _ein(client, code=EAN)
    assert erg["art"] == "bekannt" and erg["vorhanden"][0]["titel_id"] == 7
    erg = _ein(client, code=EAN, bestaetigt=True)
    assert erg["art"] == "neu" and erg["sache"]["titel_id"] == 7


def test_dvd_strichcode_ist_im_technik_lauf_unbekannt(client, katalog):
    """Treffer nur im eigenen Bereich."""
    _ein(client, code=EAN, titel_id=7, name="Drei Nachbarn und ein Hund")
    r = client.post("/api/laeufe/einbuchen", json={"bereich": "technik", "code": EAN})
    assert r.json()["art"] == "name_fehlt"


def test_medien_aus_bucht_trotzdem_ein_und_traegt_den_titel_nach(client, katalog, db_session):
    """Seit 2026-11-01: ein Neustart von medien bricht den Lauf nicht mehr ab."""
    katalog.aus = True
    erg = _ein(client, code=EAN, name="Drei Nachbarn und ein Hund – Staffel 5", medium="DVD")
    assert erg["art"] == "neu" and erg["titel_offen"] is True
    s = erg["sache"]
    assert s["titel_id"] is None and s["teil"] == "Staffel 5"
    assert medien.ohne_titel(db_session) == 1
    # Noch aus: der Nachtrag bricht ab und laesst das Stueck stehen.
    with pytest.raises(medien.NichtErreichbar):
        medien.titel_nachtragen(db_session)
    katalog.aus = False
    assert medien.titel_nachtragen(db_session) == 1
    db_session.expire_all()
    s = client.get("/api/electronics", params={"bereich": "medien"}).json()["items"][0]
    # medien bekam die Huelle und hat die Staffel abgeschnitten (hier: Attrappe
    # findet den Katalogtitel ueber den Namen ohne Staffel nicht, legt also an).
    assert s["titel_id"] is not None and s["teil"] == "Staffel 5"
    assert medien.ohne_titel(db_session) == 0


def test_kachel_sagt_wenn_titel_fehlen_und_wenn_medien_schweigt(client, katalog, monkeypatch):
    katalog.aus = True
    _ein(client, name="Marsstaub", medium="DVD")
    assert _bereich(client, "medien")["satz"]["schluessel"] == "ohne_titel"
    v = medien.Verbindung()
    v.gescheitert("medien ist gerade nicht erreichbar.")
    monkeypatch.setattr(medien, "verbindung", v)
    satz = _bereich(client, "medien")["satz"]
    assert satz["schluessel"] == "getrennt" and "antwortet seit" in satz["text"]
    assert "1 Stück wartet auf den Titel" in satz["text"]


def test_nach_fehlschlag_kuerzer_warten(monkeypatch):
    v = medien.Verbindung()
    monkeypatch.setattr(medien, "verbindung", v)
    assert medien._pause() == medien.SPIEGEL_TAKT
    pausen = []
    for _ in range(6):
        v.gescheitert("x")
        pausen.append(medien._pause())
    assert pausen == [60, 120, 240, 480, 900, 900]
    seit = v.fehler_seit
    v.gescheitert("y")
    assert v.fehler_seit == seit  # der Beginn des Ausfalls bleibt stehen
    v.ok()
    assert v.fehler_seit is None and medien._pause() == medien.SPIEGEL_TAKT


def test_titelverweis_nur_bei_filmen(client, katalog):
    b = _bereich(client, "medien")
    assert b["titel_verweis"] == "https://medien.home.arpa/#werk-von/{titel_id}"
    assert _bereich(client, "technik")["titel_verweis"] is None
    assert b["digital_verweis"] == settings.MEDIEN_WEB_URL.rstrip("/") + "/#lager/abgleich"
    assert _bereich(client, "technik")["digital_verweis"] is None


def test_titelsuche_geht_durchs_lager(client, katalog):
    r = client.get("/api/medien/titel", params={"q": "nachbarn"})
    assert r.status_code == 200 and r.json()[0]["id"] == 7


def test_filme_nicht_in_der_technik_liste(client, katalog):
    _ein(client, titel_id=7, name="Drei Nachbarn und ein Hund")
    assert client.get("/api/electronics").json()["total"] == 0
    assert client.get("/api/electronics", params={"bereich": "medien"}).json()["total"] == 1


def test_gruende_je_bereich(client, katalog):
    keller = client.post("/api/plaetze", json={"name": "Keller", "art": "raum"}).json()
    _ein(client, code=EAN, titel_id=7, name="Drei Nachbarn und ein Hund", platz_id=keller["id"])
    erg = client.post("/api/laeufe/lagern", json={"richtung": "aus", "code": EAN,
                                                  "grund": "reparatur"}).json()
    assert erg["art"] == "grund_fehlt" and erg["bereich"] == "medien"
    assert erg["gruende"] == ["rippen", "schauen", "verkauf_vorbereiten"]
    erg = client.post("/api/laeufe/lagern", json={"richtung": "aus", "code": EAN,
                                                  "grund": "rippen"}).json()
    assert erg["art"] == "gebucht" and erg["ding"]["shopfloor_grund"] == "rippen"


def test_grund_aus_fremdem_bereich_auch_am_formular_abgewiesen(client, katalog):
    s = _ein(client, titel_id=7, name="Drei Nachbarn und ein Hund")["sache"]
    r = client.put(f"/api/electronics/{s['id']}", json={"shopfloor_grund": "reparatur"})
    assert r.status_code == 422


def test_spiegel_enthaelt_nur_filme_mit_allem_was_medien_braucht(client, katalog, db_session):
    _ein(client, code=EAN, titel_id=7, name="Drei Nachbarn und ein Hund – Staffel 2", medium="DVD",
         zustand="Gut", preis=4.5)
    client.post("/api/laeufe/einbuchen", json={"bereich": "technik", "name": "Bohrer"})
    stuecke = medien.abzug(db_session)
    assert len(stuecke) == 1
    s = stuecke[0]
    assert (s["kennung"], s["titel_id"], s["teil"], s["medium"], s["zustand"], s["einstand"]) == \
        ("S-0001", 7, "Staffel 2", "DVD", "Gut", 4.5)
    assert s["verbleib"] == "shopfloor" and s["platz"] is None
    # Der Tag des Einbuchens geht mit (medien: „neu eingebucht, noch nicht digital“).
    from datetime import date
    assert s["eingebucht"] == date.today().isoformat()


def test_fremder_mandant_sieht_den_bereich_zu(client, katalog, db_session, monkeypatch):
    monkeypatch.setattr(settings, "DEFAULT_OWNER_SUB", "owner")
    db_session.info["owner_sub"] = "gast"
    assert medien.offen(db_session) is False
    with pytest.raises(DomainError):
        medien.pruefe_offen(db_session)
    db_session.info["owner_sub"] = "owner"
    assert medien.offen(db_session) is True


def test_zuruecknehmen_eines_films_stoesst_den_spiegel_an(client, katalog, monkeypatch):
    """Ein zurueckgenommener Fehlscan stand sonst bis zum naechsten Takt in medien."""
    angestossen: list[int] = []
    monkeypatch.setattr(medien, "anstossen", lambda: angestossen.append(1))
    s = _ein(client, titel_id=7, name="Drei Nachbarn und ein Hund")["sache"]
    vorher = len(angestossen)
    r = client.post("/api/laeufe/einbuchen/zuruecknehmen", json={"sache_id": s["id"]})
    assert r.status_code == 200, r.text
    assert len(angestossen) == vorher + 1


ISBN = "9783000000027"


@pytest.fixture
def ohne_upc():
    from unittest.mock import AsyncMock, patch

    with patch("app.api.routes_laeufe.BarcodeService.lookup_film", new=AsyncMock(return_value=None)) as m:
        yield m


def test_isbn_scan_bucht_das_buch_ohne_rueckfrage(client, katalog, ohne_upc):
    erg = _ein(client, code=ISBN)
    assert erg["art"] == "neu"
    s = erg["sache"]
    assert s["name"] == "Das Haus am Fluss" and s["medium"] == "Buch" and s["medientyp"] == "Buch"
    post = [kw["json"] for m, p, kw in katalog.aufrufe if m == "POST"]
    assert post == [{"titel": "", "medientyp": "Buch", "isbn": ISBN}]
    # Nie UPCitemdb fuer ein Buch.
    ohne_upc.assert_not_called()


def test_einband_aus_der_vorgabe_nur_bei_buechern(client, katalog, ohne_upc):
    # Regal voller Taschenbuecher: der Einband gilt je Durchgang und kommt ans Stueck.
    buch = _ein(client, code=ISBN, medium="Buch", einband=" Taschenbuch ")["sache"]
    assert buch["einband"] == "Taschenbuch"
    # Bei einer Scheibe wird ein mitgeschickter Einband verworfen.
    dvd = _ein(client, titel_id=7, katalogtitel="Drei Nachbarn und ein Hund", name="Drei Nachbarn und ein Hund", medium="DVD", einband="Hardcover")["sache"]
    assert dvd["einband"] is None


def test_eingetippte_isbn10_ist_kein_seriennummer(client, katalog, ohne_upc):
    erg = _ein(client, code="3-000-00002-X")
    assert erg["art"] == "neu"
    assert erg["sache"]["barcode"] == ISBN and erg["sache"].get("serial") in (None, "")


def test_zweites_exemplar_per_isbn_ist_bekannt(client, katalog, ohne_upc):
    _ein(client, code=ISBN)
    assert _ein(client, code=ISBN)["art"] == "bekannt"


def test_unbekannte_isbn_fragt_mit_hinweis_und_traegt_die_isbn_mit(client, katalog, ohne_upc):
    erg = _ein(client, code="9783161484100")
    assert erg["art"] == "name_fehlt" and "ISBN" in erg["hinweis"]
    ohne_upc.assert_not_called()
    erg = _ein(client, code="9783161484100", name="Ein altes Buch")
    assert erg["art"] == "neu" and erg["sache"]["medium"] == "Buch"
    assert [kw["json"] for m, p, kw in katalog.aufrufe if m == "POST"][-1]["isbn"] == "9783161484100"


def test_isbn_bei_stummem_medien_bucht_mit_platzhalter_und_traegt_per_isbn_nach(
        client, katalog, ohne_upc, db_session):
    """Fliessband am Regal (2026-11-15): kein Halt, wenn medien schweigt."""
    katalog.aus = True
    erg = _ein(client, code=ISBN)
    assert erg["art"] == "neu" and erg["titel_offen"] is True
    assert erg["sache"]["name"] == medien.isbn_platzhalter(ISBN) and erg["sache"]["medium"] == "Buch"
    katalog.aus = False
    katalog.aufrufe.clear()
    assert medien.titel_nachtragen(db_session) == 1
    # Nachgeschlagen wird nur die ISBN, nie der Platzhalter als Titel.
    assert [kw["json"] for m, p, kw in katalog.aufrufe if m == "POST"] == [
        {"titel": "", "medientyp": "Buch", "isbn": ISBN}]
    db_session.expire_all()
    s = client.get("/api/electronics", params={"bereich": "medien"}).json()["items"][0]
    assert s["name"] == "Das Haus am Fluss" and s["titel_id"] is not None


def test_isbn_lauf_wartet_kuerzer_als_der_nachtrag(client, katalog, ohne_upc):
    _ein(client, code=ISBN)
    kw = [kw for m, p, kw in katalog.aufrufe if m == "POST"][-1]
    assert kw["timeout"] == medien.ISBN_LAUF_TIMEOUT_SEC < medien.ISBN_TIMEOUT_SEC


def test_unbekannte_isbn_im_nachtrag_fragt_nur_einmal(client, katalog, ohne_upc, db_session, monkeypatch):
    monkeypatch.setattr(medien, "_ISBN_UNBEKANNT", set())
    katalog.aus = True
    _ein(client, code="9783161484100")
    katalog.aus = False
    assert medien.titel_nachtragen(db_session) == 0
    assert medien.titel_nachtragen(db_session) == 0
    posts = [kw["json"] for m, p, kw in katalog.aufrufe if m == "POST"]
    assert posts.count({"titel": "", "medientyp": "Buch", "isbn": "9783161484100"}) == 2  # Lauf + ein Nachtrag
    assert medien.ohne_titel(db_session) == 1


def test_buch_ohne_isbn_schickt_den_autor_mit(client, katalog, ohne_upc):
    erg = _ein(client, name="Die Glasharfe", autor="Erna Beispiel", medium="Buch")
    assert erg["art"] == "neu"
    assert [kw["json"] for m, p, kw in katalog.aufrufe if m == "POST"][-1] == {
        "titel": "Die Glasharfe", "medientyp": "Buch", "autor": "Erna Beispiel"}


def test_autor_geht_bei_filmen_nicht_mit(client, katalog):
    _ein(client, code=EAN, name="Drei Nachbarn und ein Hund", autor="Jemand", medium="DVD")
    assert "autor" not in [kw["json"] for m, p, kw in katalog.aufrufe if m == "POST"][-1]


def test_regal_zeigt_nur_buecher_mit_titel_aus_medien(client, katalog, ohne_upc):
    _ein(client, code=EAN, name="Drei Nachbarn und ein Hund", medium="DVD")
    _ein(client, code=ISBN)
    _ein(client, code=ISBN, bestaetigt=True)
    nr = next(t["id"] for t in katalog.katalog.values() if t["titel"] == "Das Haus am Fluss")
    katalog.katalog[nr].update({"autor": "Eco, Umberto", "jahr": 1982, "verlag": "Hanser", "digital": True})
    r = client.get("/api/buecher")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["anzahl"] == 2 and d["titel"] == 1 and d["ohne_platz"] == 2 and not d["medien_aus"]
    b = d["buecher"][0]
    assert (b["titel"], b["autor"], b["autor_sortiert"], b["verlag"]) == (
        "Das Haus am Fluss", "Eco, Umberto", "Eco", "Hanser")
    assert b["isbn"] == ISBN and b["exemplare"] == 2 and b["digital"] is True and b["platz_pfad"] is None


def test_regal_ohne_medien_zeigt_die_namen(client, katalog, ohne_upc):
    _ein(client, code=ISBN)
    katalog.aus = True
    d = client.get("/api/buecher").json()
    assert d["medien_aus"] is True and d["buecher"][0]["titel"] == "Das Haus am Fluss"


def test_regal_ist_zu_ohne_anbindung(client):
    assert client.get("/api/buecher").status_code >= 400


def test_nachname_beider_schreibweisen():
    from app.services.buecher import nachname
    assert nachname("Eco, Umberto") == nachname("Umberto Eco") == "Eco"
    assert nachname(None) == "" and nachname("Homer") == "Homer"


def test_medium_ohne_vorgabe_und_medientyp_zum_medium(client, katalog, ohne_upc):
    # Ohne Vorgabe (alte App): eine Scheibe ist eine DVD.
    assert _ein(client, code=EAN, name="Marsstaub")["sache"]["medium"] == "DVD"
    erg = _ein(client, name="Abbey Road", medium="CD")
    assert erg["sache"]["medium"] == "CD" and erg["sache"]["medientyp"] == "Musik"


def test_isbn_im_technik_lauf_bleibt_strichcode_ohne_medien(client, katalog):
    from unittest.mock import AsyncMock, patch

    with patch("app.api.routes_laeufe.BarcodeService.lookup", new=AsyncMock(return_value=None)):
        r = client.post("/api/laeufe/einbuchen", json={"bereich": "technik", "code": ISBN})
    assert r.json()["art"] == "name_fehlt"
    assert not [p for m, p, _ in katalog.aufrufe if m == "POST"]


def test_lagern_nur_was_eingebucht_ist_auch_per_isbn10(client, katalog, ohne_upc):
    """Owner 2026-11-07: Lagern kann man nur, was im Bestand ist."""
    platz = client.post("/api/plaetze", json={"name": "Arbeitszimmer", "art": "raum"}).json()
    lag = {"richtung": "ein", "code": "3-000-00002-X", "platz_id": platz["id"]}
    assert client.post("/api/laeufe/lagern", json=lag).json()["art"] == "unbekannt"
    _ein(client, code=ISBN)
    r = client.post("/api/laeufe/lagern", json=lag)
    assert r.status_code == 200 and r.json()["art"] not in ("unbekannt", "passt_nicht"), r.text


def test_quittung_aendert_staffel_edition_einband(client, katalog, ohne_upc, db_session):
    """2026-11-07: Staffel, Edition und Einband in der Quittung der Lager-App."""
    s = _ein(client, code=ISBN)["sache"]
    r = client.put(f"/api/electronics/{s['id']}", json={"einband": "Hardcover", "edition": " Erstausgabe "})
    assert r.status_code == 200, r.text
    assert r.json()["einband"] == "Hardcover" and r.json()["edition"] == "Erstausgabe"
    # Leer geschickt = geleert; nicht geschickt = bleibt.
    r = client.put(f"/api/electronics/{s['id']}", json={"edition": ""})
    assert r.json()["edition"] is None and r.json()["einband"] == "Hardcover"
    assert client.put(f"/api/electronics/{s['id']}", json={"medium": ""}).status_code == 422
    stueck = next(x for x in medien.abzug(db_session) if x["kennung"] == s["kennung"])
    assert stueck["einband"] == "Hardcover"


def test_staffel_nur_bei_filmen_und_medien(client):
    r = client.post("/api/laeufe/einbuchen", json={"bereich": "technik", "name": "Akkuschrauber"})
    sid = r.json()["sache"]["id"]
    assert client.put(f"/api/electronics/{sid}", json={"teil": "Staffel 1"}).status_code == 422


def test_titel_aendern_haengt_um_und_raeumt_die_dublette_weg(client, katalog):
    s = _ein(client, code=EAN, name="Drei Nachbarn und ein Hund Dvd Mint", medium="DVD")["sache"]
    dublette = s["titel_id"]
    assert dublette != 7
    r = client.post(f"/api/electronics/{s['id']}/titel", json={"titel_id": 7, "name": "Drei Nachbarn und ein Hund"})
    assert r.status_code == 200, r.text
    assert r.json()["titel_id"] == 7 and r.json()["name"] == "Drei Nachbarn und ein Hund"
    umh = [kw["json"] for m, p, kw in katalog.aufrufe if p == "/api/lager/umhaengen"]
    assert umh == [{"kennung": s["kennung"], "titel_id": 7, "alt_titel_id": dublette, "aufraeumen": True}]
    assert dublette not in katalog.katalog


def test_titel_aendern_raeumt_nicht_auf_wenn_ein_anderes_stueck_dranhaengt(client, katalog):
    a = _ein(client, code=EAN, name="Marsstaub", medium="DVD")["sache"]
    _ein(client, code=EAN, name="Marsstaub", medium="Blu-ray", bestaetigt=True)
    r = client.post(f"/api/electronics/{a['id']}/titel", json={"name": "Marsstaub II"})
    assert r.status_code == 200 and r.json()["name"] == "Marsstaub II"
    umh = [kw["json"] for m, p, kw in katalog.aufrufe if p == "/api/lager/umhaengen"]
    assert umh[0]["aufraeumen"] is False and umh[0]["alt_titel_id"] == a["titel_id"]


def test_discs_und_welche_fehlen(client, katalog):
    s = _ein(client, code=EAN, name="Marsstaub", medium="DVD")["sache"]
    assert [b["name"] for b in s["bilder"]] == ["Vorderseite", "Rückseite", "Innen", "Disc"]
    r = client.put(f"/api/electronics/{s['id']}", json={"discs": 2, "discs_fehlen": [2]})
    assert r.status_code == 200, r.text
    assert r.json()["vollstaendigkeit"] == "2 Discs, Disc 2 fehlt"
    assert client.put(f"/api/electronics/{s['id']}", json={"discs_fehlen": [3]}).status_code == 422
    # Weniger Discs: was es nicht mehr gibt, fehlt auch nicht mehr.
    r = client.put(f"/api/electronics/{s['id']}", json={"discs": 1})
    assert r.json()["discs_fehlen"] == [] and r.json()["vollstaendigkeit"] == "1 Disc"
    r = client.put(f"/api/electronics/{s['id']}", json={"discs": None})
    assert r.json()["vollstaendigkeit"] is None
    client.put(f"/api/electronics/{s['id']}", json={"discs": 3, "discs_fehlen": [1]})
    r = client.put(f"/api/electronics/{s['id']}", json={"discs": 0})
    assert r.json()["discs"] is None and r.json()["discs_fehlen"] == []


def test_discs_nur_bei_filmen(client, katalog):
    s = client.post("/api/laeufe/einbuchen", json={"bereich": "technik", "name": "Kamera"}).json()["sache"]
    assert client.put(f"/api/electronics/{s['id']}", json={"discs": 2}).status_code == 422


JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


def test_innenplatz_je_disc(client, katalog):
    """Owner 2026-11-10: mehrere Discs in einer Huelle koennen mehrere Innenbilder brauchen."""
    s = _ein(client, code=EAN, name="Herr der Ringe", medium="DVD")["sache"]
    r = client.put(f"/api/electronics/{s['id']}", json={"discs": 3})
    assert [b["platz"] for b in r.json()["bilder"]] == ["vorne", "hinten", "innen", "innen-2", "innen-3", "disc"]
    assert client.post(f"/api/sachen/{s['id']}/foto?platz=innen-3", content=JPEG).status_code == 200
    # Weniger Discs: der belegte Platz bleibt sichtbar, der leere faellt weg.
    r = client.put(f"/api/electronics/{s['id']}", json={"discs": 1})
    assert [b["platz"] for b in r.json()["bilder"]] == ["vorne", "hinten", "innen", "innen-2", "innen-3", "disc"]
    assert client.post(f"/api/sachen/{s['id']}/foto?platz=innen-9", content=JPEG).status_code == 422


def test_spiegel_schickt_die_bilder_die_medien_will(client, katalog, db_session):
    s = _ein(client, code=EAN, titel_id=7, name="Marsstaub", medium="DVD")["sache"]
    client.post(f"/api/sachen/{s['id']}/foto?platz=hinten", content=JPEG)
    stueck = medien.abzug(db_session)[0]
    name = stueck["bilder"]["hinten"]
    # Was medien in der Antwort auf den Abzug als `bilder_gesucht` nennt:
    assert medien.bilder_senden([["S-0001", "hinten", name], ["S-0001", "innen", "sache-1-1.jpg"]]) == 1
    # Nur was es gibt; eine fehlende Datei wird uebersprungen, nicht geraten.
    assert katalog.bilder == [("S-0001/hinten", name, JPEG)]


def test_neuer_film_nur_ueber_ein_werk(client, katalog):
    """Owner 2026-11-10: „Alles muss eine IMDb-Kennung haben". medien legt einen neuen
    Film nur noch zu einem Werk an; das Lager fragt dann nach einem Werk."""
    katalog.nur_mit_werk = True
    # Nur ein Name, den der Katalog nicht kennt: kein Stueck, sondern die Frage.
    erg = _ein(client, code=EAN, name="Nachtfalke", medium="DVD", medientyp="Film")
    assert erg["art"] == "name_fehlt" and erg["werk_waehlen"] is True and "Werk" in erg["hinweis"]
    # Die Suche bietet mit `werke=1` das Werk an, ohne den Schalter nicht.
    assert client.get("/api/medien/titel", params={"q": "nachtfalke"}).json() == []
    werk = client.get("/api/medien/titel", params={"q": "nachtfalke", "werke": 1}).json()
    assert [(w["id"], w["tt"], w["titel"]) for w in werk] == [(None, "tt9000001", "Nachtfalke")]
    erg = _ein(client, code=EAN, name="Nachtfalke", tt="tt9000001", medium="DVD", medientyp="Film")
    assert erg["art"] == "neu" and erg["sache"]["name"] == "Nachtfalke" and erg["sache"]["titel_id"] is not None
    assert ("POST", "/api/lager/titel", {"json": {"tt": "tt9000001"}}) in katalog.aufrufe
    # Ein bekannter Name geht weiter ohne Werk.
    assert _ein(client, code="4000000000020", name="Drei Nachbarn und ein Hund", medium="DVD",
                medientyp="Serie")["sache"]["titel_id"] == 7


def test_titel_aendern_auf_ein_werk(client, katalog):
    erg = _ein(client, code=EAN, name="Drei Nachbarn und ein Hund", medium="DVD", medientyp="Serie")
    r = client.post(f"/api/electronics/{erg['sache']['id']}/titel", json={"tt": "tt9000001"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Nachtfalke" and r.json()["titel_id"] != 7
