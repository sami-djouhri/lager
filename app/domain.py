"""Core domain primitives: errors, unit helpers, FIFO ordering."""

from __future__ import annotations

import math
from datetime import date, datetime


class DomainError(Exception):
    """Raised for business-rule violations. Carries machine-readable details."""

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


# ---------------------------------------------------------------------------
# Unit helpers (MVP: g, ml, piece)
# ---------------------------------------------------------------------------

VALID_UNITS = {"g", "ml", "piece"}

UNIT_ALIASES: dict[str, str] = {
    "gram": "g",
    "grams": "g",
    "gramm": "g",
    "kg": "g",
    "milliliter": "ml",
    "milliliters": "ml",
    "liter": "ml",
    "l": "ml",
    "stueck": "piece",
    "stk": "piece",
    "stück": "piece",
    "pcs": "piece",
}

# Aliase, die nicht 1:1 auf die Basiseinheit abbilden: Mengen müssen mitskaliert
# werden (1 kg = 1000 g). Ohne diesen Faktor würde "1 kg" als "1 g" gespeichert.
UNIT_SCALE: dict[str, float] = {
    "kg": 1000.0,
    "l": 1000.0,
    "liter": 1000.0,
}


def normalise_unit(raw: str) -> str:
    """Alias auf die Basiseinheit abbilden, ohne zu pruefen.

    Fuer Werte, die schon gespeichert sind: eine alte Zeile mit einer Einheit,
    die heute niemand mehr eingeben kann, soll lesbar bleiben. Eingaben gehen
    durch ``validate_unit``.
    """
    low = raw.strip().lower()
    return UNIT_ALIASES.get(low, low)


def validate_unit(raw: str) -> str:
    """Eine EINGEGEBENE Einheit pruefen und auf die Basiseinheit bringen.

    Ohne diese Pruefung landete jeder Text bis 20 Zeichen als Einheit im
    Bestand ("Dose", "EL"); der Posten liess sich danach weder verbrauchen
    noch gegen den Mindestbestand rechnen, weil keine andere Einheit dazu passt.
    """
    unit = normalise_unit(raw) if isinstance(raw, str) else ""
    if unit not in VALID_UNITS:
        raise DomainError(
            f"Unbekannte Einheit: {raw!r}",
            {"unit": raw, "erlaubt": sorted(VALID_UNITS | set(UNIT_ALIASES))},
        )
    return unit


def normalise_amount(amount: float, raw_unit: str) -> tuple[float, str]:
    """Menge + Einheit gemeinsam auf die Basiseinheit bringen (1 kg → 1000 g).

    Die Menge muss eine endliche Zahl sein: NaN und unendlich wuerden jede
    Summe verderben, in der sie spaeter stehen.
    """
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(amount):
        raise DomainError("Menge ist keine endliche Zahl", {"amount": repr(amount)})
    low = raw_unit.strip().lower()
    return amount * UNIT_SCALE.get(low, 1.0), UNIT_ALIASES.get(low, low)


def assert_unit_compatible(a: str, b: str) -> None:
    na, nb = normalise_unit(a), normalise_unit(b)
    if na != nb:
        raise DomainError(
            f"Einheiten inkompatibel: {a!r} vs {b!r}",
            {"unit_a": a, "unit_b": b},
        )


# ---------------------------------------------------------------------------
# Reihenfolge des Verbrauchs
# ---------------------------------------------------------------------------

def _tag(wert) -> date | None:
    """Den Kalendertag aus Datum, Zeitstempel oder ISO-Text lesen; sonst None."""
    if isinstance(wert, datetime):
        return wert.date()
    if isinstance(wert, date):
        return wert
    if isinstance(wert, str):
        try:
            return date.fromisoformat(wert.strip()[:10])
        except ValueError:
            return None
    return None


def fifo_sort_key(entry) -> tuple:
    """Zuerst, was zuerst ablaeuft (FEFO), bei gleichem MHD der aeltere Einkauf (FIFO).

    Reihenfolge: MHD aufsteigend, Posten ohne MHD danach; dann Kaufdatum
    aufsteigend, ohne Kaufdatum danach; zuletzt die Nummer. Verglichen werden
    Kalendertage, nicht Texte: ein MHD mit Uhrzeit oder als ISO-Text ordnet
    sich am selben Tag ein, ein unlesbares zaehlt wie keines.
    """
    mhd = _tag(entry.mhd)
    gekauft = _tag(entry.purchase_date)
    return (mhd is None, mhd or date.max, gekauft is None, gekauft or date.max, entry.id)
