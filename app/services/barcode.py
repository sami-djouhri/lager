"""Barcode service: OpenFoodFacts (Vorraete) und UPCitemdb (Filme & Medien).

Filme gehen seit 2026-11-07 an eine fremde EAN-Datenbank. Das ist eine
ausdrueckliche Owner-Ausnahme (06.11.) zur Regel, keine Sammelabfragen ueber
eigene Titel nach draussen zu schicken: abgefragt wird nur der eine Strichcode,
den man gerade in der Hand haelt, nie ein Bestand.
"""

from __future__ import annotations

import re

import httpx

from app.config import settings
from app.logging import get_logger

logger = get_logger(__name__)


class BarcodeService:
    OPENFOODFACTS_URL = "https://world.openfoodfacts.org/api/v2/product/{barcode}.json"

    async def lookup(self, barcode: str) -> dict | None:
        """Query OpenFoodFacts for product data.

        Returns a dict with name, category, nutrition, image_url or None.
        """
        url = self.OPENFOODFACTS_URL.format(barcode=barcode)
        try:
            async with httpx.AsyncClient(
                timeout=settings.OPENFOODFACTS_TIMEOUT_SEC
            ) as client:
                resp = await client.get(url)
                if resp.status_code != 200:
                    return None
                try:
                    data = resp.json()
                except (ValueError, TypeError) as exc:
                    logger.warning(
                        "openfoodfacts_json_parse_failed",
                        barcode=barcode,
                        error=str(exc),
                    )
                    return None
        except (httpx.TimeoutException, httpx.ConnectError):
            return None

        if data.get("status") != 1:
            return None

        product = data.get("product", {})
        name = (
            product.get("product_name_de")
            or product.get("product_name")
            or ""
        )
        if not name:
            return None

        nutrients = product.get("nutriments", {})
        nutrition = {
            "kcal": nutrients.get("energy-kcal_100g", 0),
            "protein_g": nutrients.get("proteins_100g", 0),
            "carbs_g": nutrients.get("carbohydrates_100g", 0),
            "fat_g": nutrients.get("fat_100g", 0),
            "fiber_g": nutrients.get("fiber_100g", 0),
        }

        category = product.get("categories_tags_de") or product.get("categories", "")
        if isinstance(category, list):
            category = category[0] if category else ""

        return {
            "barcode": barcode,
            "name": name.strip(),
            "category": category[:100] if category else None,
            "nutrition_per_100": nutrition,
            "image_url": product.get("image_url"),
        }

    UPCITEMDB_URL = "https://api.upcitemdb.com/prod/trial/lookup"

    async def lookup_film(self, barcode: str) -> dict | None:
        """Titel einer Disc ueber UPCitemdb (frei, ohne Schluessel, gedrosselt).

        Gibt ``{"name": ...}`` mit bereinigtem Titel zurueck oder None.
        """
        stand, treffer = await self.film_nachschlagen(barcode)
        return treffer

    async def film_nachschlagen(self, barcode: str) -> tuple[str, dict | None]:
        """Wie `lookup_film`, aber mit Stand: ``gefunden``, ``unbekannt`` oder ``fehler``.

        Die Erkennung (`app/services/erkennung.py`) merkt sich „unbekannt“ und
        fragt nie wieder; ein Fehler (gedrosselt, kein Netz) darf das nicht.
        """
        try:
            async with httpx.AsyncClient(timeout=settings.OPENFOODFACTS_TIMEOUT_SEC) as client:
                resp = await client.get(self.UPCITEMDB_URL, params={"upc": barcode})
                if resp.status_code == 404:
                    return "unbekannt", None
                if resp.status_code != 200:
                    return "fehler", None
                daten = resp.json()
        except (httpx.HTTPError, ValueError, TypeError):
            return "fehler", None
        for item in daten.get("items") or []:
            roh = str(item.get("title") or "")
            titel = filmtitel_bereinigen(roh)
            if titel:
                jahr = re.search(r"\b(19[0-9]{2}|20[0-9]{2})\b", roh)
                return "gefunden", {"barcode": barcode, "name": titel, "roh": roh[:300],
                                    "jahr": int(jahr.group(1)) if jahr else None}
        return "unbekannt", None


_ZUSATZ = re.compile(
    r"\s*[\(\[][^\)\]]*(dvd|blu-?ray|bd|4k|uhd|edition|disc|widescreen|fullscreen|region|fsk|\d{4})[^\)\]]*[\)\]]",
    re.IGNORECASE,
)
_TRAEGER = re.compile(
    r"\s+(?:[-–:,|/]\s*)?\b(dvd|blu-?ray|bluray|bd|4k|uhd|steelbook|fsk\s*\d*|ab\s+\d+\s+jahren|"
    r"\d+\s*-?\s*discs?|vhs|pal|region\s*\d)\b.*$",
    re.IGNORECASE,
)
# Zustandswoerter aus Angeboten, nur am Ende.
_ZUSTAND = re.compile(
    r"\s*(?:[-–:,|/]\s*)?\b(mint|neu|neuwertig|wie neu|ovp|new|sealed|top|gut|sehr gut|zustand)\s*$",
    re.IGNORECASE,
)


def filmtitel_bereinigen(titel: str) -> str:
    """„Inception (DVD, 2010) [Widescreen]“ -> „Inception“,
    „Last Samurai Dvd Fsk 16 Mint“ -> „Last Samurai“."""
    t = _ZUSATZ.sub("", titel)
    t = _TRAEGER.sub("", t)
    vorher = None
    while vorher != t:
        vorher, t = t, _ZUSTAND.sub("", t)
    return t.strip(" -–:,|/")[:200]



def teil_aus_titel(text: str | None) -> str | None:
    """„Drei Nachbarn und ein Hund – Staffel 3" -> „Staffel 3" (wie medien `teil_aus_huelle`).

    Eine Box ist EIN Stueck mit `teil` = „Staffel 1–5".
    """
    m = re.search(r"(?:staffel|season)\s*(\d+)(?:\s*[-–]\s*(\d+))?", text or "", re.I)
    if not m:
        return None
    return f"Staffel {m.group(1)}" + (f"–{m.group(2)}" if m.group(2) else "")


# „2 Discs“, „2-Disc“, „3 DVDs“, „2-Blu-ray-Set“; „Doppel-DVD“ zaehlt als zwei.
# Eine Zahl mit Leerzeichen und Einzahl zaehlt nicht: „Apollo 13 DVD“ und „Apollo 13 - DVD“ sind Titel.
_DISCS = re.compile(r"\b(\d{1,2})(?:-(?:disc|dvd|blu-?ray)|\s+(?:discs|dvds|blu-?rays)|\s+disc\s+set)\b",
                    re.IGNORECASE)
_DOPPEL = re.compile(r"\bdoppel-?\s*(?:dvd|disc|blu-?ray)\b|\bdouble\s+disc\b", re.IGNORECASE)
# Nur feste Wendungen: ein einzelnes „Edition“ nennen Haendler fuer jede Ausgabe.
_EDITIONEN = (
    (re.compile(r"\bspecial\s+edition\b", re.I), "Special Edition"),
    (re.compile(r"\blimited\s+edition\b", re.I), "Limited Edition"),
    (re.compile(r"\bcollector'?s?\s+edition\b", re.I), "Collector's Edition"),
    (re.compile(r"\bultimate\s+edition\b", re.I), "Ultimate Edition"),
    (re.compile(r"\bdeluxe\s+edition\b", re.I), "Deluxe Edition"),
    (re.compile(r"\bextended\s+(?:edition|cut|version)\b", re.I), "Extended Edition"),
    (re.compile(r"\bdirector'?s\s+cut\b", re.I), "Director's Cut"),
    (re.compile(r"\bkinofassung\b", re.I), "Kinofassung"),
    (re.compile(r"\buncut\b", re.I), "Uncut"),
    (re.compile(r"\bsteel-?book\b", re.I), "Steelbook"),
    (re.compile(r"\bmediabook\b", re.I), "Mediabook"),
)


def angaben_aus_haendlertitel(roh: str | None) -> dict:
    """Staffel, Edition und Disc-Anzahl aus einem Haendlertitel (Owner 2026-11-13:
    „Staffel und Edition moeglichst automatisch“). Nur was sicher drinsteht; der
    Owner korrigiert in der Quittung.

    „Breaking Bad - Staffel 2 [4 DVDs]“ -> {"teil": "Staffel 2", "discs": 4},
    „Gladiator (Extended Edition, 2 Discs)“ -> {"edition": "Extended Edition", "discs": 2}.
    """
    t = roh or ""
    aus: dict = {}
    teil = teil_aus_titel(t)
    if teil:
        aus["teil"] = teil
    m = _DISCS.search(t)
    if m and 1 <= int(m.group(1)) <= 60:
        aus["discs"] = int(m.group(1))
    elif _DOPPEL.search(t):
        aus["discs"] = 2
    editionen = [name for muster, name in _EDITIONEN if muster.search(t)]
    if editionen:
        aus["edition"] = ", ".join(editionen)
    return aus


_UHD = re.compile(r"\b(?:4k|uhd|ultra[\s-]?hd)\b", re.IGNORECASE)
_BLURAY = re.compile(r"\bblu-?ray", re.IGNORECASE)
_DVD = re.compile(r"\bdvds?\b", re.IGNORECASE)


def medium_aus_haendlertitel(roh: str | None) -> str | None:
    """Das Medium, wenn der Haendlertitel es eindeutig nennt, sonst ``None``.

    Ohne diese Regel wurde im Lauf mit „Automatisch“ jede Disc ohne ISBN eine
    DVD, auch wenn der gespeicherte Haendlertitel „[Blu-ray]“ sagte; ein
    gemischter Stapel stand danach komplett als DVD im Lager. Ein Kombipack
    („Blu-ray + DVD“) bleibt offen, dort entscheidet weiter die Vorgabe.
    Werte wie ``MEDIEN`` in ``frontend/src/plaetze.ts``.
    """
    t = roh or ""
    if _UHD.search(t):
        return "4K UHD"
    if _BLURAY.search(t) and not _DVD.search(t):
        return "Blu-ray"
    return None
