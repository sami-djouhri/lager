"""Knopf „zu Marktdienst" und Rueckmeldung als Abgang (app/services/verkaufsstelle.py).

Marktdienst ist hier eine Attrappe im Speicher, die wie die Engine antwortet
(`/api/engine/v1/verkauf`). Geprueft wird vor allem die Trennung, die der
Owner am 2026-11-09 betont hat: „verkaufen" (Absicht, `sell_decision`) und
„verkauft" (Abgang) sind zwei Zustaende.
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


class _Marktdienst:
    """Die Engine im Kleinen: Stuecke je Schluessel, Aenderungszaehler als `bis`."""

    def __init__(self) -> None:
        self.stuecke: dict[str, dict] = {}
        self.aufrufe: list[tuple[str, str, dict | None]] = []
        self.takt = 0

    def _stempel(self) -> str:
        self.takt += 1
        return f"2026-11-09T12:00:{self.takt:02d}"

    def __call__(self, methode, url, headers=None, json=None, timeout=None):  # noqa: A002
        assert headers == {"Authorization": "Bearer probe-token"}
        teile = urlparse(url)
        pfad = teile.path.removeprefix("/api/engine/v1")
        self.aufrufe.append((methode, pfad, json))
        if methode == "GET" and pfad == "/verkauf":
            seit = parse_qs(teile.query).get("geaendert_seit", [""])[0]
            neu = [s for s in self.stuecke.values() if s["geaendert"] > seit]
            return _Antwort(200, {"stuecke": neu, "bis": f"2026-11-09T12:00:{self.takt:02d}"})
        schluessel = pfad.removeprefix("/verkauf/")
        if methode == "PUT":
            s = self.stuecke.setdefault(schluessel, {"schluessel": schluessel, "status": "offen"})
            s.update(json, geaendert=self._stempel())
            return _Antwort(200, s)
        if methode == "DELETE":
            s = self.stuecke.get(schluessel)
            if s is None:
                return _Antwort(404, {"detail": "unbekannt"})
            if s["status"] == "verkauft":
                return _Antwort(409, {"detail": "schon verkauft"})
            s.update(status="zurueckgezogen", geaendert=self._stempel())
            return _Antwort(200, s)
        raise AssertionError(f"unerwartet: {methode} {pfad}")

    def verkaufen(self, schluessel: str, **mehr) -> None:
        self.stuecke[schluessel].update(status="verkauft", **mehr, geaendert=self._stempel())


@pytest.fixture
def mw(monkeypatch):
    attrappe = _Marktdienst()
    monkeypatch.setattr(settings, "MARKTDIENST_BASE_URL", "http://marktdienst.invalid")
    monkeypatch.setattr(settings, "MARKTDIENST_ENGINE_TOKEN", "probe-token")
    monkeypatch.setattr(verkaufsstelle, "_seit", None)
    monkeypatch.setattr(httpx, "request", attrappe)
    return attrappe


def _sache(client, **mehr):
    felder = {"name": "ThinkPad T480", "brand": "Lenovo", "model": "T480", "category": "Laptop",
              "purchase_price": 120, "notes": "Kratzer links, Ladegeraet im Keller"} | mehr
    r = client.post("/api/electronics", json=felder)
    assert r.status_code == 201, r.text
    return r.json()


def test_knopf_nur_mit_entscheid_verkaufen(client, mw):
    s = _sache(client)
    assert s["marktdienst_grund"].startswith("erst den Entscheid")
    r = client.post(f"/api/electronics/{s['id']}/marktdienst")
    assert r.status_code == 422
    assert mw.aufrufe == []


def test_uebergeben_schickt_keine_notiz_und_laesst_den_entscheid(client, mw):
    s = _sache(client, sell_decision="verkaufen")
    assert s["marktdienst_grund"] is None
    r = client.post(f"/api/electronics/{s['id']}/marktdienst")
    assert r.status_code == 200, r.text
    a = r.json()
    assert (a["marktdienst"], a["sell_decision"], a["abgang"]) == ("offen", "verkaufen", None)
    methode, pfad, gesendet = mw.aufrufe[-1]
    assert (methode, pfad) == ("PUT", f"/verkauf/{s['kennung']}")
    assert gesendet == {"bezeichnung": "ThinkPad T480", "zustand": "Gut", "menge": 1,
                        "warengruppe": "Laptop", "marke": "Lenovo", "modell": "T480",
                        "einkaufspreis": 120.0}


def test_teiletraeger_darf_im_einsatz_nicht(client, mw):
    assert _sache(client, sell_decision="teiletraeger")["marktdienst_grund"] is None
    s = _sache(client, name="NAS", sell_decision="verkaufen", shopfloor_grund="im_einsatz")
    assert s["marktdienst_grund"] == "im Einsatz"
    assert client.post(f"/api/electronics/{s['id']}/marktdienst").status_code == 422


def test_verkauft_wird_abgang_entscheid_bleibt_verkaufen(client, mw):
    s = _sache(client, sell_decision="verkaufen")
    client.post(f"/api/electronics/{s['id']}/marktdienst")
    mw.verkaufen(s["kennung"], erloes="185.00", plattform="ebay", verkauft_am="2026-11-08")
    r = client.post("/api/electronics/marktdienst/abgleich")
    assert r.status_code == 200, r.text
    assert r.json()["geaendert"] == 1
    a = client.get(f"/api/electronics/{s['id']}").json()
    assert (a["abgang"], a["abgang_am"], a["erloes"], a["abgang_plattform"]) == \
        ("verkauft", "2026-11-08", 185.0, "eBay")
    assert (a["marktdienst"], a["sell_decision"]) == ("verkauft", "verkaufen")
    assert client.get("/api/electronics").json()["items"] == []


def test_zurueckgenommener_abgang_kommt_nicht_wieder(client, mw):
    """Nach einem Neustart holt der Abgleich alles noch einmal (Zeiger im Speicher)."""
    s = _sache(client, sell_decision="verkaufen")
    client.post(f"/api/electronics/{s['id']}/marktdienst")
    mw.verkaufen(s["kennung"], erloes="185.00", plattform="ebay")
    client.post("/api/electronics/marktdienst/abgleich")
    assert client.delete(f"/api/electronics/{s['id']}/abgang").status_code == 200
    verkaufsstelle._seit = None  # wie nach einem Neustart
    assert client.post("/api/electronics/marktdienst/abgleich").json()["geaendert"] == 0
    assert client.get(f"/api/electronics/{s['id']}").json()["abgang"] is None


def test_zurueck_auf_behalten_zieht_sofort_zurueck(client, mw):
    s = _sache(client, sell_decision="verkaufen")
    client.post(f"/api/electronics/{s['id']}/marktdienst")
    r = client.put(f"/api/electronics/{s['id']}", json={"sell_decision": "behalten"})
    assert r.status_code == 200, r.text
    assert mw.aufrufe[-1][:2] == ("DELETE", f"/verkauf/{s['kennung']}")
    assert r.json()["marktdienst"] is None


def test_abgang_von_hand_zieht_zurueck_verkauft_dort_bleibt(client, mw):
    s = _sache(client, sell_decision="verkaufen")
    client.post(f"/api/electronics/{s['id']}/marktdienst")
    client.post(f"/api/electronics/{s['id']}/abgang", json={"abgang": "weg"})
    assert mw.stuecke[s["kennung"]]["status"] == "zurueckgezogen"

    t = _sache(client, name="Monitor", sell_decision="verkaufen")
    client.post(f"/api/electronics/{t['id']}/marktdienst")
    mw.verkaufen(t["kennung"], erloes="40.00", plattform="kleinanzeigen")
    # Von Hand verkauft, bevor der Abgleich lief: Marktdienst lehnt das Zurueckziehen
    # ab (409), der Abgang von Hand bleibt, die Markierung zieht beim Abgleich nach.
    r = client.post(f"/api/electronics/{t['id']}/abgang", json={"abgang": "verkauft", "erloes": 40})
    assert r.status_code == 200, r.text
    client.post("/api/electronics/marktdienst/abgleich")
    a = client.get(f"/api/electronics/{t['id']}").json()
    assert (a["abgang"], a["erloes"], a["marktdienst"]) == ("verkauft", 40.0, "verkauft")


def test_loeschen_gesperrt_solange_in_marktdienst(client, mw):
    s = _sache(client, sell_decision="verkaufen")
    client.post(f"/api/electronics/{s['id']}/marktdienst")
    assert client.delete(f"/api/electronics/{s['id']}").status_code == 422
    client.delete(f"/api/electronics/{s['id']}/marktdienst")
    assert client.delete(f"/api/electronics/{s['id']}").status_code == 204


def test_ohne_token_bleibt_der_knopf_aus(client, monkeypatch):
    monkeypatch.setattr(settings, "MARKTDIENST_ENGINE_TOKEN", "")
    s = _sache(client, sell_decision="verkaufen")
    assert client.post("/api/electronics/marktdienst/abgleich").json()["angebunden"] is False
    r = client.post(f"/api/electronics/{s['id']}/marktdienst")
    assert r.status_code == 422
    assert "nicht angebunden" in r.json()["error"]


def test_verkaufen_setzt_entscheid_und_uebergibt(client, mw):
    s = _sache(client)
    assert (s["verbleib"], s["shopfloor_grund"], s["sell_decision"]) == ("shopfloor", None, "behalten")
    r = client.post(f"/api/electronics/{s['id']}/verkaufen")
    assert r.status_code == 200, r.text
    a = r.json()
    assert (a["sell_decision"], a["marktdienst"], a["shopfloor_grund"]) == ("verkaufen", "offen", "verkauf_vorbereiten")
    assert mw.aufrufe[-1][:2] == ("PUT", f"/verkauf/{s['kennung']}")


def test_verkaufen_ohne_marktdienst_setzt_nur_den_entscheid(client, monkeypatch):
    monkeypatch.setattr(settings, "MARKTDIENST_ENGINE_TOKEN", "")
    s = _sache(client)
    a = client.post(f"/api/electronics/{s['id']}/verkaufen").json()
    assert (a["sell_decision"], a["marktdienst"], a["shopfloor_grund"]) == ("verkaufen", None, None)


def test_verkaufen_im_einsatz_geht_nicht(client, mw):
    s = _sache(client, name="NAS", shopfloor_grund="im_einsatz")
    assert client.post(f"/api/electronics/{s['id']}/verkaufen").status_code == 422
    assert mw.aufrufe == []
