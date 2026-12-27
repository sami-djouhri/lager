"""Barcode service: OpenFoodFacts (Vorraete) und UPCitemdb (Filme & Medien).

Filme gehen seit 2026-11-07 an eine fremde EAN-Datenbank. Das ist eine
ausdrueckliche Owner-Ausnahme (06.11.) zur Regel, keine Sammelabfragen ueber
eigene Titel nach draussen zu schicken: abgefragt wird nur der eine Strichcode,
den man gerade in der Hand haelt, nie ein Bestand.
"""

from __future__ import annotations

import re
import threading
import time
from collections import deque

import httpx

from app.config import settings
from app.logging import get_logger

logger = get_logger(__name__)


class UpcDrossel:
    """Wie viel UPCitemdb gerade zulaesst (Trial ohne Schluessel, seit 2026-12-13).

    Der freie Zugang nimmt etwa 6 Abfragen je Minute und 100 am Tag. Darueber
    antwortete er mit 429, der Lauf hielt das fuer „Quelle gestoert“ und fragte bei
    jeder weiteren Disc nach dem Titel, ohne Vorschlag. Jetzt rechnet das Lager
    selbst mit: die Minute zaehlt es, den Tag nennt UPCitemdb im Antwortkopf
    (`X-RateLimit-Remaining`, `X-RateLimit-Reset`). Ist nichts frei, wird gar nicht
    erst gefragt (kein Warten auf die Zeitgrenze im Lauf).

    `vorrang` haelt die Abfragen frei fuer den Lauf: der Nachtrag im Hintergrund
    fragt nur, wenn seit `LAUF_RUHE_SEC` kein Scan mehr kam.
    """

    JE_MINUTE = 6
    LAUF_RUHE_SEC = 120.0

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._zeiten: deque[float] = deque()
        self.gesperrt_bis = 0.0
        self.letzter_lauf = -1e9

    def _frei_ab(self, jetzt: float) -> float:
        while self._zeiten and jetzt - self._zeiten[0] >= 60:
            self._zeiten.popleft()
        ab = self.gesperrt_bis
        if len(self._zeiten) >= self.JE_MINUTE:
            ab = max(ab, self._zeiten[0] + 60)
        return ab

    def nehmen(self, lauf: bool = True) -> bool:
        """Eine Abfrage reservieren; False, wenn UPCitemdb sie jetzt ablehnen wuerde."""
        jetzt = time.time()
        with self._lock:
            if lauf:
                self.letzter_lauf = jetzt
            elif jetzt - self.letzter_lauf < self.LAUF_RUHE_SEC:
                return False
            if self._frei_ab(jetzt) > jetzt:
                return False
            self._zeiten.append(jetzt)
            return True

    def antwort(self, status: int, kopf: httpx.Headers | dict) -> None:
        """Den Stand aus der Antwort uebernehmen: 429 sperrt bis zum genannten Reset."""
        jetzt = time.time()
        try:
            rest = int(kopf.get("x-ratelimit-remaining", ""))
        except (TypeError, ValueError):
            rest = None
        try:
            reset = float(kopf.get("x-ratelimit-reset", ""))
        except (TypeError, ValueError):
            reset = None
        if status != 429 and rest != 0:
            return
        bis = reset if reset and reset > jetzt else jetzt + 60
        with self._lock:
            neu = bis > self.gesperrt_bis + 1
            self.gesperrt_bis = max(self.gesperrt_bis, bis)
        if neu:
            logger.warning("upcitemdb_gedrosselt", status=status, rest=rest,
                           frei_in_s=int(bis - jetzt))


drossel = UpcDrossel()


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

    async def film_nachschlagen(self, barcode: str, lauf: bool = True) -> tuple[str, dict | None]:
        """Wie `lookup_film`, aber mit Stand: ``gefunden``, ``unbekannt`` oder ``fehler``.

        Die Erkennung (`app/services/erkennung.py`) merkt sich „unbekannt“ und
        fragt nie wieder; ein Fehler (gedrosselt, kein Netz) darf das nicht.
        `lauf=False` fuer den Nachtrag im Hintergrund (`drossel.nehmen`).
        """
        if not drossel.nehmen(lauf):
            return "fehler", None
        try:
            async with httpx.AsyncClient(timeout=settings.OPENFOODFACTS_TIMEOUT_SEC) as client:
                resp = await client.get(self.UPCITEMDB_URL, params={"upc": barcode})
                drossel.antwort(resp.status_code, resp.headers)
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
