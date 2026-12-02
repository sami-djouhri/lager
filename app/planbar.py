"""Was fuer den Mindestbestand zaehlt (Owner 2026-11-14).

Planbar ist ein Posten, der weder angebrochen ist (`opened_at`) noch an einem
Platz liegt, der als angebrochen gilt (Kuehlschrank, auch jedes Fach darin).
Noch nicht eingelagert (Shopfloor) ist planbar: frisch gekauft ist ungeoeffnet.

Nur Mindestbestand, Einkaufsliste und „knapp“ rechnen mit planbar. Bestand,
Verfuegbarkeit (`/api/stock/available`, MealPrep) und Fristen sehen weiter
alles: was im Kuehlschrank liegt, soll eingeplant und aufgebraucht werden.
"""

from __future__ import annotations

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.models import Platz, StockEntry


def angebrochene_plaetze(db: Session) -> set[int]:
    """Plaetze mit Schalter samt allen Plaetzen darunter."""
    eltern = dict(db.execute(select(Platz.id, Platz.eltern_id)).all())
    markiert = set(db.execute(select(Platz.id).where(Platz.gilt_angebrochen.is_(True))).scalars())
    if not markiert:
        return set()
    ergebnis = set()
    for pid in eltern:
        weg, p = set(), pid
        while p is not None and p not in weg:
            if p in markiert:
                ergebnis.add(pid)
                break
            weg.add(p)
            p = eltern.get(p)
    return ergebnis


def planbar(db: Session):
    """WHERE-Bedingung fuer planbare Posten."""
    plaetze = angebrochene_plaetze(db)
    bedingung = StockEntry.opened_at.is_(None)
    if plaetze:
        bedingung = and_(bedingung, or_(StockEntry.platz_id.is_(None),
                                        StockEntry.platz_id.notin_(plaetze)))
    return bedingung


def platz_gilt_angebrochen(platz: Platz | None) -> bool:
    weg = set()
    while platz is not None and platz.id not in weg:
        if platz.gilt_angebrochen:
            return True
        weg.add(platz.id)
        platz = platz.eltern
    return False


def ist_angebrochen(entry: StockEntry) -> bool:
    return entry.opened_at is not None or platz_gilt_angebrochen(entry.platz)
