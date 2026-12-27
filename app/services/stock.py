"""Stock service: booking in/out, FIFO consumption, availability, expiry."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain import DomainError, assert_unit_compatible, fifo_sort_key
from app.models import ConsumptionEvent, Platz, Product, StockEntry
from app.planbar import ist_angebrochen, planbar
from app.schemas import StockEntryCreate, StockEntryUpdate
from app.services.plaetze import PlatzService, protokolliere


def check_low_stock(db: Session, product_id: int) -> dict | None:
    """Prüft, ob Produkt unter min_stock liegt. None wenn ok oder kein min_stock gesetzt."""
    product = db.get(Product, product_id)
    if not product or not product.min_stock or product.min_stock <= 0:
        return None
    unit = product.min_stock_unit or product.default_unit
    total = db.execute(
        select(func.coalesce(func.sum(StockEntry.quantity), 0.0)).where(
            StockEntry.product_id == product_id,
            StockEntry.unit == unit,
            StockEntry.quantity > 0,
            planbar(db),
        )
    ).scalar()
    current = round(float(total), 4)
    if current >= product.min_stock:
        return None
    return {
        "product_id": product_id,
        "product_name": product.name,
        "current_stock": current,
        "min_stock": product.min_stock,
        "min_stock_unit": unit,
        "deficit": round(product.min_stock - current, 4),
    }


class StockService:
    def __init__(self, db: Session):
        self.db = db

    # ----- queries -----

    def list_entries(
        self,
        product_id: int | None = None,
        location: str | None = None,
        platz_id: int | None = None,
        only_positive: bool = True,
        offset: int = 0,
        limit: int = 200,
        bereich: str | None = None,
    ) -> tuple[list[StockEntry], int]:
        stmt = select(StockEntry)
        if bereich:
            stmt = stmt.join(Product, StockEntry.product_id == Product.id).where(
                Product.bereich == bereich
            )
        if product_id is not None:
            stmt = stmt.where(StockEntry.product_id == product_id)
        if location:
            # Alter Filter nach Ortstext: Name des Platzes.
            stmt = stmt.where(
                StockEntry.platz_id.in_(select(Platz.id).where(Platz.name == location))
            )
        if platz_id is not None:
            stmt = stmt.where(StockEntry.platz_id == platz_id)
        if only_positive:
            stmt = stmt.where(StockEntry.quantity > 0)
        rows = sorted(self.db.execute(stmt).scalars().all(), key=fifo_sort_key)
        return rows[offset : offset + limit], len(rows)

    def get_entry(self, entry_id: int) -> StockEntry | None:
        return self.db.get(StockEntry, entry_id)

    def get_available(self, product_id: int, unit: str) -> float:
        stmt = select(StockEntry).where(
            StockEntry.product_id == product_id,
            StockEntry.unit == unit,
            StockEntry.quantity > 0,
        )
        rows = self.db.execute(stmt).scalars().all()
        return round(sum(r.quantity for r in rows), 4)

    def get_expiring(self, days: int = 7) -> list[StockEntry]:
        cutoff = date.today() + timedelta(days=days)
        stmt = select(StockEntry).where(
            StockEntry.quantity > 0,
            StockEntry.mhd is not None,
            StockEntry.mhd <= cutoff,
        )
        rows = self.db.execute(stmt).scalars().all()
        return sorted(rows, key=fifo_sort_key)

    # ----- mutations -----

    def add(self, data: StockEntryCreate) -> StockEntry:
        product = self.db.get(Product, data.product_id)
        if not product:
            raise DomainError(
                "Produkt nicht gefunden", {"product_id": data.product_id}
            )
        entry = StockEntry(
            product_id=data.product_id,
            quantity=data.quantity,
            unit=data.unit,
            mhd=data.mhd,
            purchase_date=data.purchase_date,
            platz_id=self._platz_id(data.platz_id, data.location),
            lot_note=data.lot_note,
            preis=data.preis,
            eingangsmenge=data.quantity,
        )
        self.db.add(entry)
        self.db.flush()
        return entry

    def update_entry(self, entry_id: int, data: StockEntryUpdate) -> StockEntry:
        entry = self.get_entry(entry_id)
        if not entry:
            raise DomainError(
                "Bestandseintrag nicht gefunden", {"entry_id": entry_id}
            )
        if data.quantity is not None:
            entry.quantity = data.quantity
        if data.unit is not None:
            entry.unit = data.unit
        if data.mhd is not None:
            entry.mhd = data.mhd
        if data.purchase_date is not None:
            entry.purchase_date = data.purchase_date
        gesetzt = data.model_fields_set
        if "platz_id" in gesetzt or data.location is not None:
            neu = self._platz_id(data.platz_id, data.location)
            protokolliere(self.db, "posten", entry.id, "platz_id", entry.platz_id, neu)
            entry.platz_id = neu
        if data.lot_note is not None:
            entry.lot_note = data.lot_note
        if "opened_at" in gesetzt:
            # null = doch ungeoeffnet (falsch markiert)
            protokolliere(self.db, "posten", entry.id, "opened_at", entry.opened_at, data.opened_at)
            entry.opened_at = data.opened_at
        if "preis" in gesetzt:
            protokolliere(self.db, "posten", entry.id, "preis", entry.preis, data.preis)
            entry.preis = data.preis
        # Wer die Menge im Lauf korrigiert, bevor etwas verbraucht ist, meint
        # die Eingangsmenge. Danach bleibt sie stehen: sonst rechnete der
        # Preis je Einheit mit dem Rest statt mit dem Eingang.
        if data.quantity is not None and not entry.consumption_events:
            entry.eingangsmenge = entry.quantity
        self.db.flush()
        return entry

    def delete_entry(self, entry_id: int) -> None:
        entry = self.get_entry(entry_id)
        if not entry:
            raise DomainError(
                "Bestandseintrag nicht gefunden", {"entry_id": entry_id}
            )
        from app.services import papierkorb
        protokolliere(self.db, "posten", entry.id, "geloescht", entry.quantity, None)
        papierkorb.posten_ablegen(self.db, entry)
        # Der Verbrauch liegt mit im Papierkorb und kommt mit dem Posten zurueck;
        # stehen gelassen scheiterte das Loeschen an stock_entry_id NOT NULL.
        for c in list(entry.consumption_events):
            self.db.delete(c)
        self.db.delete(entry)
        self.db.flush()

    # ----- FIFO consumption -----

    def consume(
        self,
        product_id: int,
        amount: float,
        unit: str,
        reason: str = "verbraucht",
        source: str = "manual",
        ref_type: str | None = None,
        ref_id: int | None = None,
    ) -> list[ConsumptionEvent]:
        alle = self._sorted_entries(product_id, unit)
        if not alle:
            raise DomainError(
                f"Kein Bestand fuer Produkt {product_id}",
                {"product_id": product_id},
            )
        entries = [e for e in alle if not ist_angebrochen(e)]
        if not entries:
            raise DomainError(
                "Kein ungeöffneter Bestand. Angebrochenes geht nur ganz ab.",
                {"product_id": product_id},
            )

        events: list[ConsumptionEvent] = []
        remaining = round(amount, 4)
        for entry in entries:
            if remaining <= 0:
                break
            assert_unit_compatible(unit, entry.unit)
            take = round(min(entry.quantity, remaining), 4)
            entry.quantity = round(entry.quantity - take, 4)
            remaining = round(remaining - take, 4)
            event = ConsumptionEvent(
                stock_entry_id=entry.id,
                amount=take,
                unit=unit,
                reason=reason,
                source=source,
                ref_type=ref_type,
                ref_id=ref_id,
            )
            self.db.add(event)
            events.append(event)

        if remaining > 0.001:
            raise DomainError(
                f"Nicht genug Bestand: {amount} {unit} angefordert, "
                f"{round(amount - remaining, 4):.1f} verfuegbar",
                {"product_id": product_id, "missing": round(remaining, 4)},
            )

        self.db.flush()
        return events

    def ausbuchen_ganz(
        self,
        entry_ids: list[int],
        reason: str,
        source: str = "manual",
    ) -> list[ConsumptionEvent]:
        """Bucht jeden genannten Posten mit seinem ganzen Rest aus.

        Alles oder nichts: ist ein Posten unbekannt (auch: eines anderen
        Mandanten) oder schon leer, wird keiner gebucht. Eine veraltete
        Auswahl, etwa weil ein zweites Geraet inzwischen verbraucht hat, soll
        neu geladen werden, statt still einen Teil zu buchen.
        """
        ids = list(dict.fromkeys(entry_ids))
        entries = {e.id: e for e in (self.get_entry(i) for i in ids) if e is not None}
        fehlen = [i for i in ids if i not in entries]
        leer = [i for i in ids if i in entries and entries[i].quantity <= 0]
        if fehlen or leer:
            raise DomainError(
                "Auswahl ist nicht mehr aktuell, bitte neu laden",
                {"fehlen": fehlen, "leer": leer},
            )

        events: list[ConsumptionEvent] = []
        for i in ids:
            entry = entries[i]
            event = ConsumptionEvent(
                stock_entry_id=entry.id,
                amount=entry.quantity,
                unit=entry.unit,
                reason=reason,
                source=source,
            )
            entry.quantity = 0
            self.db.add(event)
            events.append(event)
        self.db.flush()
        return events

    def consume_for_recipe(
        self,
        recipe_ingredients: list[dict],
        source: str = "mealprep",
        ref_type: str | None = "recipe",
        ref_id: int | None = None,
    ) -> list[ConsumptionEvent]:
        # Pre-check: all ingredients available
        # Dieselbe Sicht wie `consume`: nur nicht angebrochene Posten zaehlen,
        # und dieselbe Zutat mehrmals in der Liste summiert sich. Vorher sagte die
        # Vorpruefung "da", und die Buchung scheiterte an "kein ungeoeffneter Bestand".
        bedarf: dict[tuple[int, str], float] = {}
        for ing in recipe_ingredients:
            k = (ing["product_id"], ing["unit"])
            bedarf[k] = bedarf.get(k, 0.0) + float(ing["amount"])
        missing = []
        for ing in recipe_ingredients:
            k = (ing["product_id"], ing["unit"])
            if k not in bedarf:
                continue
            avail = round(sum(e.quantity for e in self._sorted_entries(*k) if not ist_angebrochen(e)), 4)
            ing = {**ing, "amount": bedarf.pop(k)}
            if avail < ing["amount"] - 0.001:
                missing.append({
                    "product_id": ing["product_id"],
                    "needed": round(ing["amount"], 2),
                    "available": round(avail, 2),
                    "unit": ing["unit"],
                })
        if missing:
            raise DomainError("Zutaten fehlen", {"missing": missing})

        # Consume all ingredients
        all_events: list[ConsumptionEvent] = []
        for ing in recipe_ingredients:
            events = self.consume(
                product_id=ing["product_id"],
                amount=ing["amount"],
                unit=ing["unit"],
                reason=ing.get("reason", "verbraucht"),
                source=ing.get("source") or source,
                ref_type=ing.get("ref_type") or ref_type,
                ref_id=ing.get("ref_id") if ing.get("ref_id") is not None else ref_id,
            )
            all_events.extend(events)

        return all_events

    def anbrechen(self, product_ids: list[int]) -> list[dict]:
        """Je Produkt: liegt schon Angebrochenes da, wurde davon gekocht;
        sonst wird der aelteste planbare Posten angebrochen."""
        ergebnis = []
        for pid in dict.fromkeys(product_ids):
            rows = sorted(self.db.execute(select(StockEntry).where(
                StockEntry.product_id == pid, StockEntry.quantity > 0)).scalars().all(),
                key=fifo_sort_key)
            offen = [e for e in rows if ist_angebrochen(e)]
            if offen:
                ergebnis.append({"product_id": pid, "ergebnis": "schon_angebrochen",
                                 "stock_entry_id": offen[0].id})
            elif rows:
                e = rows[0]
                protokolliere(self.db, "posten", e.id, "opened_at", None, date.today())
                e.opened_at = date.today()
                ergebnis.append({"product_id": pid, "ergebnis": "angebrochen",
                                 "stock_entry_id": e.id})
            else:
                ergebnis.append({"product_id": pid, "ergebnis": "kein_bestand",
                                 "stock_entry_id": None})
        self.db.flush()
        return ergebnis

    # ----- internal -----

    def _platz_id(self, platz_id: int | None, location: str | None) -> int | None:
        """`platz_id` gewinnt; sonst der alte Ortstext; sonst Shopfloor."""
        svc = PlatzService(self.db)
        if platz_id is not None:
            return svc.get(platz_id).id
        platz = svc.aus_ortstext(location)
        return platz.id if platz else None

    def _sorted_entries(self, product_id: int, unit: str) -> list[StockEntry]:
        stmt = select(StockEntry).where(
            StockEntry.product_id == product_id,
            StockEntry.unit == unit,
            StockEntry.quantity > 0,
        )
        rows = self.db.execute(stmt).scalars().all()
        return sorted(rows, key=fifo_sort_key)
