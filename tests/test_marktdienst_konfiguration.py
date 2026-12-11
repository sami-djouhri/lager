"""marktdienst ohne Konfiguration bricht sauber ab.

Die Adresse von marktdienst stand bis zum 2026-09-05 als Vorbelegung im
Quelltext und zeigte auf einen Rechner im Heimnetz. Seither ist sie leer, weil
dieses Repo veroeffentlicht werden soll und ein Selbsthoster diesen Dienst nicht
hat.

Der Test sichert genau den Fall ab, der dabei leicht uebersehen wird: mit
leerer Adresse ginge der Aufruf an einen Pfad ohne Wirt. httpx wirft dafuer
``InvalidURL``, und das ist **kein** ``httpx.HTTPError``. Der bestehende
except-Zweig haette ihn also nicht gefangen, und aus einer fehlenden
Konfiguration waere ein 500 geworden statt einer Meldung, die sagt, was fehlt.
"""

import pytest

from app.config import settings
from app.domain import DomainError
from app.services import marktdienst


class _Asset:
    """Minimal, damit der Cache-Zweig nicht greift und wir am Aufruf landen."""

    id = 1
    name = "Testgeraet"
    category = None
    market_value_cents = None
    market_value_eur = None
    market_value_at = None
    barcode = None
    brand = None
    model = None
    condition = "Gut"


def test_ohne_adresse_klare_meldung_statt_500(monkeypatch):
    monkeypatch.setattr(settings, "MARKTDIENST_BASE_URL", "")
    with pytest.raises(DomainError) as f:
        marktdienst.refresh_market_value(_Asset(), force=True)
    assert "nicht konfiguriert" in str(f.value)


def test_mit_adresse_wird_der_aufruf_versucht(monkeypatch):
    """Gegenprobe: die Sperre darf nicht immer greifen, sonst ist sie ein Aus-Schalter."""
    from app.services import verkaufsstelle
    monkeypatch.setattr(settings, "MARKTDIENST_BASE_URL", "http://192.0.2.10:8120")
    monkeypatch.setattr(settings, "MARKTDIENST_ENGINE_TOKEN", "probe")

    def _fehlschlag(*a, **k):
        raise verkaufsstelle.httpx.ConnectError("kein Netz im Test")

    monkeypatch.setattr(verkaufsstelle.httpx, "request", _fehlschlag)
    with pytest.raises(DomainError) as f:
        marktdienst.refresh_market_value(_Asset(), force=True)
    # Andere Meldung als oben: der Aufruf wurde versucht und scheiterte am Netz.
    assert "nicht erreichbar" in str(f.value)


class _Antwort:
    def __init__(self, daten, status=200):
        import json
        self.status_code, self._daten = status, daten
        self.content = json.dumps(daten).encode()
        self.text = self.content.decode()

    def json(self):
        return self._daten


def _engine(monkeypatch, festpreis):
    """Engine-Attrappe: merkt sich, was hinausging, und antwortet mit `festpreis`."""
    from app.services import verkaufsstelle
    monkeypatch.setattr(settings, "MARKTDIENST_BASE_URL", "http://192.0.2.10:8120")
    monkeypatch.setattr(settings, "MARKTDIENST_ENGINE_TOKEN", "probe")
    gesendet = []

    def _request(methode, url, **kw):
        gesendet.append((methode, url, kw.get("json")))
        return _Antwort({"festpreis": festpreis, "aus_zwischenspeicher": False})

    monkeypatch.setattr(verkaufsstelle.httpx, "request", _request)
    return gesendet


def test_engine_statt_crawler_mit_gtin(monkeypatch):
    """Seit 2026-11-22 fragt lager die Preis-Engine; mit Strichcode geht nur die GTIN hinaus."""
    gesendet = _engine(monkeypatch, {"anzahl": 5, "median": "42.50"})
    asset = _Asset()
    asset.barcode, asset.condition = "4006381333931", "Gut"
    ergebnis = marktdienst.refresh_market_value(asset, force=True)
    assert asset.market_value_eur == 42.5 and ergebnis.samples == 5
    methode, url, daten = gesendet[0]
    assert methode == "POST" and url.endswith("/api/engine/v1/sofort")
    assert daten == {"gtin": "4006381333931", "zustaende": ["wie_neu", "gebraucht"]}


def test_ohne_gtin_marke_und_modell_und_zu_wenig_angebote(monkeypatch):
    gesendet = _engine(monkeypatch, {"anzahl": 2, "median": "10.00"})
    asset = _Asset()
    asset.barcode, asset.condition = "QR-ABC", "Neu"
    asset.brand, asset.model = "Lenovo", "ThinkPad T480"
    marktdienst.refresh_market_value(asset, force=True)
    assert gesendet[0][2] == {"abfrage": "Lenovo ThinkPad T480", "zustaende": ["neu"]}
    # Zwei Angebote sind eine Einzelmeinung: kein Median.
    assert asset.market_value_eur is None and asset.market_value_at is not None
