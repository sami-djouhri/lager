"""Immer im Haus: Vorraete mit Mindestbestand als feste Grundausstattung.

Owner 2026-11-27: neben den wechselnden Gerichten soll es Essentials immer
geben (eine Dose Thunfisch, eine Packung Reis, Nudeln). Das Lager gibt das
Minimum vor, MealPrep verplant die Packungen innerhalb ihres MHD, und was
nachgekauft werden muss, plant finanzen als Ausgabe ein.

Ein Essential ist jedes Produkt mit ``min_stock > 0``, es gibt kein zweites
Feld dafuer. Drei Fragen, drei Antworten:

- ``uebersicht``: je Essential Bestand, Minimum und jede Packung mit
  ``verplanen_ab``.
- ``verplanen``: die Packungen, die MealPrep jetzt einplanen soll.
- ``nachkauf``: was in den naechsten Tagen nachgekauft werden muss, mit Euro.

**Vorlauf als Anteil der Haltbarkeit** (Owner 2026-11-27): eine Packung ist
ab dem letzten Viertel ihrer Haltbarkeit faellig, hoechstens 60 und mindestens
14 Tage vor dem MHD. Reis mit zwei Jahren kommt so etwa zwei Monate vorher dran,
Joghurt in seiner letzten Woche (kuerzer als 14 Tage haltbar = ab Eingang).
Ohne Eingangsdatum gilt ``shelf_life_days_default`` des Produkts, sonst
``VORLAUF_OHNE_EINGANG``.

Der Bestand gegen das Minimum ist nur ``planbar`` (app/planbar.py) und nur in
der Vergleichseinheit, wie ``StatsService.low_stock``. Verplanen sieht dagegen
jede Packung mit MHD, auch die angebrochene: aufbrauchen soll man sie trotzdem.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Product, StockEntry
from app.planbar import ist_angebrochen

VORLAUF_ANTEIL = 0.25
VORLAUF_MIN_TAGE = 14
VORLAUF_MAX_TAGE = 60
VORLAUF_OHNE_EINGANG = 30


def vorlauf_tage(haltbarkeit_tage: int | None) -> int:
    """Wie viele Tage vor dem MHD eine Packung verplant werden soll."""
    if haltbarkeit_tage is None or haltbarkeit_tage <= 0:
        return VORLAUF_OHNE_EINGANG
    tage = round(haltbarkeit_tage * VORLAUF_ANTEIL)
    return max(VORLAUF_MIN_TAGE, min(VORLAUF_MAX_TAGE, tage))


def _eingang(e: StockEntry) -> date | None:
    if e.purchase_date:
        return e.purchase_date
    return e.created_at.date() if e.created_at else None


def verplanen_ab(e: StockEntry) -> date | None:
    """Ab wann die Packung eingeplant werden soll; ohne MHD nie."""
    if e.mhd is None:
        return None
    eingang = _eingang(e)
    if eingang is not None and eingang <= e.mhd:
        haltbarkeit = (e.mhd - eingang).days
    else:
        haltbarkeit = e.product.shelf_life_days_default if e.product else None
    ab = e.mhd - timedelta(days=vorlauf_tage(haltbarkeit))
    # Nie vor dem Eingang: was kuerzer haltbar ist als der Vorlauf, ist ab
    # dem ersten Tag faellig, nicht rueckwirkend.
    if eingang is not None and ab < eingang <= e.mhd:
        return eingang
    return ab


@dataclass
class _Essential:
    produkt: Product
    einheit: str
    posten: list[StockEntry]

    def planbare(self) -> list[StockEntry]:
        return [p for p in self.posten if p.unit == self.einheit and not ist_angebrochen(p)]

    def bestand(self) -> float:
        return sum(p.quantity for p in self.planbare())


class ImmerImHaus:
    def __init__(self, db: Session, heute: date | None = None):
        self.db = db
        self.heute = heute or date.today()

    def _essentials(self, bereich: str | None) -> list[_Essential]:
        stmt = select(Product).where(Product.min_stock.is_not(None), Product.min_stock > 0)
        if bereich:
            stmt = stmt.where(Product.bereich == bereich)
        produkte = list(self.db.execute(stmt.order_by(Product.name)).scalars())
        if not produkte:
            return []
        posten: dict[int, list[StockEntry]] = {}
        for e in self.db.execute(
            select(StockEntry).where(StockEntry.product_id.in_([p.id for p in produkte]),
                                     StockEntry.quantity > 0)
        ).scalars():
            posten.setdefault(e.product_id, []).append(e)
        return [_Essential(p, p.min_stock_unit or p.default_unit, posten.get(p.id, []))
                for p in produkte]

    def _posten_dict(self, e: StockEntry) -> dict:
        ab = verplanen_ab(e)
        return {
            "id": e.id, "menge": round(e.quantity, 2), "unit": e.unit, "mhd": e.mhd,
            "verplanen_ab": ab,
            "faellig": ab is not None and ab <= self.heute and e.mhd >= self.heute,
            "abgelaufen": e.mhd is not None and e.mhd < self.heute,
            "angebrochen": ist_angebrochen(e),
        }

    def uebersicht(self, bereich: str | None = None) -> list[dict]:
        ergebnis = []
        for ess in self._essentials(bereich):
            p = ess.produkt
            bestand = ess.bestand()
            posten = sorted(ess.posten, key=lambda e: (e.mhd is None, e.mhd or date.max, e.id))
            ergebnis.append({
                "product_id": p.id, "product_name": p.name, "bereich": p.bereich,
                "product_foto": p.foto,
                "min_stock": p.min_stock, "max_stock": p.max_stock, "unit": ess.einheit,
                "bestand": round(bestand, 2),
                "unter_minimum": bestand < p.min_stock,
                "posten": [self._posten_dict(e) for e in posten],
            })
        return ergebnis

    def verplanen(self, tage: int = 0, bereich: str | None = None) -> list[dict]:
        """Packungen von Essentials, die bis heute + ``tage`` faellig werden.

        Abgelaufenes fehlt: das heisst wegwerfen, nicht einplanen
        (``/api/critical`` meldet es).
        """
        grenze = self.heute + timedelta(days=tage)
        ergebnis = []
        for ess in self._essentials(bereich):
            for e in ess.posten:
                ab = verplanen_ab(e)
                if ab is None or ab > grenze or e.mhd < self.heute:
                    continue
                ergebnis.append({
                    "product_id": ess.produkt.id, "product_name": ess.produkt.name,
                    "stock_entry_id": e.id, "menge": round(e.quantity, 2), "unit": e.unit,
                    "mhd": e.mhd, "verplanen_ab": ab,
                })
        ergebnis.sort(key=lambda r: (r["mhd"], r["product_name"].lower(), r["stock_entry_id"]))
        return ergebnis

    def nachkauf(self, tage: int = 30, bereich: str | None = None) -> dict:
        """Was bis heute + ``tage`` nachgekauft werden muss, damit das Minimum haelt.

        Jede planbare Packung, deren MHD in den Zeitraum faellt, gilt bis dahin
        als aufgebraucht (verplant oder weg). Faellt der Rest unter das Minimum,
        wird bis zum Hoechstbestand aufgefuellt, wie die Einkaufsliste
        (``ShoppingService``, Owner 2026-11-14).

        ``jetzt``: schon heute unter dem Minimum, steht also auf der
        Einkaufsliste. ``demnaechst``: erst im Zeitraum. Wer beides addiert
        und zur Schaetzung der Einkaufsliste legt, zaehlt ``jetzt`` doppelt.
        """
        grenze = self.heute + timedelta(days=tage)
        preise = self._preise_je_einheit()
        positionen = []
        for ess in self._essentials(bereich):
            p = ess.produkt
            bestand = ess.bestand()
            ziel = max(p.max_stock or 0, p.min_stock)
            if bestand < p.min_stock:
                menge, am, jetzt = ziel - bestand, self.heute, True
            else:
                rest, am = bestand, None
                for e in sorted((e for e in ess.planbare() if e.mhd is not None and e.mhd <= grenze),
                                key=lambda e: (e.mhd, e.id)):
                    rest -= e.quantity
                    if rest < p.min_stock:
                        am = max(e.mhd, self.heute)
                        break
                if am is None:
                    continue
                # Alles bis zur Grenze ablaufende ist weg, nicht nur bis zum
                # ersten Unterschreiten: sonst fehlt die zweite Packung, die
                # eine Woche spaeter ablaeuft.
                rest = bestand - sum(e.quantity for e in ess.planbare()
                                     if e.mhd is not None and e.mhd <= grenze)
                menge, jetzt = ziel - rest, False
            preis = preise.get((p.id, ess.einheit))
            positionen.append({
                "product_id": p.id, "product_name": p.name, "bereich": p.bereich,
                "menge": round(menge, 2), "unit": ess.einheit, "am": am, "jetzt": jetzt,
                "euro": round(menge * preis, 2) if preis is not None else None,
            })
        positionen.sort(key=lambda r: (r["am"], r["product_name"].lower()))

        def _summe(auswahl):
            return round(sum(r["euro"] for r in auswahl if r["euro"] is not None), 2)

        jetzt = [r for r in positionen if r["jetzt"]]
        demnaechst = [r for r in positionen if not r["jetzt"]]
        return {
            "tage": tage, "bis": grenze, "positionen": positionen,
            "jetzt_eur": _summe(jetzt), "demnaechst_eur": _summe(demnaechst),
            "demnaechst_mit_preis": sum(1 for r in demnaechst if r["euro"] is not None),
            "demnaechst_ohne_preis": sum(1 for r in demnaechst if r["euro"] is None),
        }

    def _preise_je_einheit(self) -> dict[tuple[int, str], float]:
        """Letzter bezahlter Preis je Einheit, Quelle wie ``/api/preise``."""
        ergebnis: dict[tuple[int, str], float] = {}
        for e in self.db.execute(
            select(StockEntry)
            .where(StockEntry.preis.is_not(None), StockEntry.preis > 0,
                   StockEntry.eingangsmenge.is_not(None), StockEntry.eingangsmenge > 0)
            .order_by(StockEntry.created_at.desc(), StockEntry.id.desc())
        ).scalars():
            ergebnis.setdefault((e.product_id, e.unit), e.preis / e.eingangsmenge)
        return ergebnis
