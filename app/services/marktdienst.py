"""Marktwert-Ermittlung ueber die Preis-Engine von marktdienst (node1).

Seit 2026-11-22 fragt lager die Engine (`POST /api/engine/v1/sofort`, eBay-
Festpreise, eigenes Kontingent des Lager-Schluessels) statt des alten
Kleinanzeigen-Crawlers `/api/crawl/search`, so wie medien. Mit gueltigem
Strichcode geht nur die GTIN hinaus, sonst Marke und Modell bzw. der Name.
Unter drei Festpreisen gibt es keinen Median, ein einzelnes Angebot ist eine
Einzelmeinung. Das Ergebnis wird mit Zeitstempel an der Sache gecacht (TTL via
MARKTDIENST_CACHE_TTL_MINUTES).
"""

import re
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.domain import DomainError
from app.models import Sache

MINDEST_ANGEBOTE = 3


class MarketValueResult:
    def __init__(self, asset: Sache, samples: int, from_cache: bool) -> None:
        self.asset = asset
        self.samples = samples
        self.from_cache = from_cache


def _cache_fresh(asset: Sache) -> bool:
    if asset.market_value_at is None:
        return False
    at = asset.market_value_at
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    age = datetime.now(timezone.utc) - at
    return age < timedelta(minutes=settings.MARKTDIENST_CACHE_TTL_MINUTES)


def refresh_market_value(asset: Sache, force: bool = False) -> MarketValueResult:
    """Holt den Median-Marktpreis via marktdienst und schreibt ihn ans Asset.

    Commit macht der Aufrufer (Route). Wirft DomainError, wenn marktdienst
    nicht erreichbar ist: der gecachte Wert bleibt dann unangetastet.
    """
    if not force and _cache_fresh(asset):
        return MarketValueResult(asset, samples=0, from_cache=True)

    # marktdienst ist eine optionale Anbindung an einen Dienst, den es nur in
    # dieser Installation gibt. Ohne Adresse und Schluessel hier abbrechen statt
    # eine Adresse ohne Wirt anzufragen (InvalidURL ist kein httpx.HTTPError und
    # kaeme als 500 heraus).
    if not (settings.MARKTDIENST_BASE_URL and settings.MARKTDIENST_ENGINE_TOKEN):
        raise DomainError(
            "marktdienst ist nicht konfiguriert",
            {"hinweis": "MARKTDIENST_BASE_URL und MARKTDIENST_ENGINE_TOKEN setzen, sonst bleibt der Marktwert leer"},
        )
    from app.services.verkaufsstelle import _ruf

    ergebnis = _ruf("POST", "/sofort", json=frage(asset))
    festpreis = ergebnis.get("festpreis") or {}
    anzahl = int(festpreis.get("anzahl") or 0)
    median = festpreis.get("median")
    asset.market_value_eur = round(float(median), 2) if median is not None and anzahl >= MINDEST_ANGEBOTE else None
    asset.market_value_at = datetime.now(timezone.utc)
    return MarketValueResult(asset, samples=anzahl, from_cache=False)


def _pruefziffer_stimmt(ziffern: str) -> bool:
    *rumpf, pruef = (int(z) for z in ziffern)
    summe = sum(z * (3 if i % 2 == 0 else 1) for i, z in enumerate(reversed(rumpf)))
    return (10 - summe % 10) % 10 == pruef


def gtin(barcode: str | None) -> str | None:
    """EAN/UPC mit stimmender Pruefziffer, sonst None (QR-Kennungen, Seriennummern)."""
    z = re.sub(r"[\s-]", "", barcode or "")
    if re.fullmatch(r"\d{8}|\d{12,14}", z) and _pruefziffer_stimmt(z):
        return z
    return None


def frage(asset: Sache) -> dict:
    """Was an die Engine geht: GTIN oder Suchtext, dazu die passenden Zustaende."""
    zustand = getattr(asset, "condition", None)
    if zustand == "Neu":
        zustaende = ["neu"]
    elif zustand == "Beschädigt":
        zustaende = ["defekt"]
    else:
        zustaende = ["wie_neu", "gebraucht"]
    kennung = gtin(getattr(asset, "barcode", None))
    if kennung:
        return {"gtin": kennung, "zustaende": zustaende}
    marke, modell = getattr(asset, "brand", None), getattr(asset, "model", None)
    text = " ".join(t for t in (marke, modell) if t) if modell else asset.name
    return {"abfrage": text[:300], "zustaende": zustaende}
