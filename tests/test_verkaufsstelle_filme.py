"""Knopf „Verkaufen" an Filmen (Owner 2026-11-10): er schreibt die Entscheidung in medien.

medien ist hier eine Attrappe (`POST /api/lager/verkaufen`); Marktdienst darf bei
Filmen nie direkt gerufen werden, die fuehrt medien unter `ex-<nr>`.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.config import settings
from app.services import verkaufsstelle


class _Antwort:
    def __init__(self, status: int, daten: dict | None = None) -> None:
        self.status_code = status
        self._daten = daten or {}
        self.content = json.dumps(self._daten).encode()
        self.text = self.content.decode()

    def json(self) -> dict:
        return self._daten


class _Medien:
    def __init__(self) -> None:
        self.aufrufe: list[tuple[str, str, dict]] = []
        self.antwort: tuple[int, dict] | None = None

    def __call__(self, methode, url, headers=None, params=None, **_):
        teile = urlparse(url)
        assert teile.netloc == "medien:8000", f"Film darf nur medien rufen, nicht {url}"
        self.aufrufe.append((methode, teile.path, dict(params or parse_qs(teile.query))))
        if self.antwort:
            return _Antwort(*self.antwort)
        wahl = (params or {}).get("wahl")
        return _Antwort(200, {"kennung": params["kennung"], "marktdienst": None,
                              "entscheidung": "Verkaufen" if wahl == "verkaufen" else "Behalten"})


@pytest.fixture
def medien(monkeypatch):
    attrappe = _Medien()
    monkeypatch.setattr(settings, "MEDIEN_BASE_URL", "http://medien:8000")
    monkeypatch.setattr(settings, "MEDIEN_TOKEN", "probe")
    monkeypatch.setattr(settings, "MARKTDIENST_BASE_URL", "http://marktdienst.invalid")
    monkeypatch.setattr(settings, "MARKTDIENST_ENGINE_TOKEN", "probe-token")
    monkeypatch.setattr(httpx, "request", attrappe)
    return attrappe


def _film(client, db_session):
    from app.models import Sache
    r = client.post("/api/electronics", json={"name": "Nachtfalke (1995)"})
    assert r.status_code == 201, r.text
    # Filme entstehen im Lauf ueber medien; hier reicht der Bereich an der Zeile.
    db_session.get(Sache, r.json()["id"]).bereich = "medien"
    db_session.commit()
    return client.get(f"/api/electronics/{r.json()['id']}").json()


def test_verkaufen_und_zurueck_gehen_ueber_medien(client, db_session, medien):
    f = _film(client, db_session)
    assert f["marktdienst_grund"] is None
    r = client.post(f"/api/electronics/{f['id']}/marktdienst")
    assert r.status_code == 200, r.text
    assert r.json()["marktdienst"] == "medien"
    assert medien.aufrufe == [("POST", "/api/lager/verkaufen", {"kennung": f["kennung"], "wahl": "verkaufen"})]
    r = client.delete(f"/api/electronics/{f['id']}/marktdienst")
    assert r.status_code == 200 and r.json()["marktdienst"] is None
    assert medien.aufrufe[-1][2]["wahl"] == "behalten"


def test_stand_aus_dem_abzug_auch_bei_entscheid_in_medien(client, db_session, medien):
    f = _film(client, db_session)
    from app.models import Sache
    assert verkaufsstelle.verkaufsweg_anwenden(db_session, {f["kennung"]: "inseriert"}) == 1
    db_session.commit()
    assert db_session.get(Sache, f["id"]).marktdienst == "inseriert"
    assert verkaufsstelle.verkaufsweg_anwenden(db_session, {f["kennung"]: "entschieden"}) == 1
    assert db_session.get(Sache, f["id"]).marktdienst == "medien"
    # In medien auf Behalten: die Kennung fehlt in der Liste.
    assert verkaufsstelle.verkaufsweg_anwenden(db_session, {}) == 1
    assert db_session.get(Sache, f["id"]).marktdienst is None


def test_noch_nicht_in_medien_gibt_einen_satz(client, db_session, medien):
    f = _film(client, db_session)
    medien.antwort = (404, {"detail": "unbekannt"})
    r = client.post(f"/api/electronics/{f['id']}/marktdienst")
    assert r.status_code == 422 and "noch nicht angekommen" in r.text


def test_abzug_antwort_zieht_den_stand_nach(client, db_session, medien, monkeypatch):
    from app import db as lager_db
    from app.models import Sache
    from app.services import medien as medien_dienst
    from tests.conftest import TestSession

    f = _film(client, db_session)
    monkeypatch.setattr(lager_db, "SessionLocal", TestSession)
    medien_dienst._verkaufsweg_uebernehmen({f["kennung"]: "reserviert"})
    db_session.expire_all()
    assert db_session.get(Sache, f["id"]).marktdienst == "reserviert"
    medien_dienst._verkaufsweg_uebernehmen(None)
    db_session.expire_all()
    assert db_session.get(Sache, f["id"]).marktdienst == "reserviert"


def test_frisch_eingebuchter_film_verkaufen_vor_dem_einlagern(client, db_session, medien):
    from app.models import Sache
    f = _film(client, db_session)
    assert (f["verbleib"], f["shopfloor_grund"]) == ("shopfloor", None)
    r = client.post(f"/api/electronics/{f['id']}/verkaufen")
    assert r.status_code == 200, r.text
    # Wartet nicht mehr aufs Einlagern, sondern liegt unter „Verkauf vorbereiten“.
    assert (r.json()["marktdienst"], r.json()["shopfloor_grund"]) == ("medien", "verkauf_vorbereiten")
    assert medien.aufrufe[-1][2]["wahl"] == "verkaufen"
    gruppen = {g["grund"]: [d["name"] for d in g["dinge"]] for g in client.get("/api/shopfloor").json()["gruppen"]}
    assert "Nachtfalke (1995)" in gruppen["verkauf_vorbereiten"] and "Nachtfalke (1995)" not in gruppen[None]
    # Inseriert bleibt der Grund; zurueck auf Behalten nimmt nur diesen Grund weg.
    verkaufsstelle.verkaufsweg_anwenden(db_session, {f["kennung"]: "inseriert"})
    assert db_session.get(Sache, f["id"]).shopfloor_grund == "verkauf_vorbereiten"
    r = client.delete(f"/api/electronics/{f['id']}/marktdienst")
    assert (r.json()["marktdienst"], r.json()["shopfloor_grund"]) == (None, None)


def test_verkaufen_laesst_einen_anderen_grund_stehen(client, db_session, medien):
    from app.models import Sache
    f = _film(client, db_session)
    s = db_session.get(Sache, f["id"])
    s.shopfloor_grund = "rippen"
    db_session.commit()
    r = client.post(f"/api/electronics/{f['id']}/verkaufen")
    assert r.json()["shopfloor_grund"] == "rippen"
    r = client.delete(f"/api/electronics/{f['id']}/marktdienst")
    assert r.json()["shopfloor_grund"] == "rippen"
