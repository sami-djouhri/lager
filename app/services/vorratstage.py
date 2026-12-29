"""Vorratstage: wie lange der Kellerbestand reicht (VORRAT_KONZEPT.md, Z1, Entscheid C).

Fuer jeden Essential (``min_stock > 0``) Kellerbestand durch mittleren
Tagesverbrauch; gezeigt wird der kleinste Wert mit seinem Artikel.

Drei Regeln, damit die Zahl nicht nach Messung aussieht, wo keine ist:

* **Verbrauch heisst Kellerentnahme.** Gemessen wird, was den Keller verlaesst
  (Platzwechsel eines Postens von einem Platz unter ``streng`` auf einen Platz
  ausserhalb oder ohne Platz, K3), nicht der Verbrauch in der Wohnung: die ist
  geschaetzt und bucht ihren Verbrauch erst spaet oder gar nicht. Die Menge
  einer Entnahme ist die Eingangsmenge des Postens, denn unter ``streng`` ist
  jede Packung eine Zeile (K1). Wird eine Entnahme zurueckgenommen (der Posten
  kommt wieder unter ``streng``), zaehlt sie nicht.
* **Erst ab Verlauf.** Tagesverbrauch = Menge der Entnahmen nach der ersten
  geteilt durch die Tage zwischen erster und letzter Entnahme. Das braucht
  mindestens ``MIN_ENTNAHMEN`` Entnahmen ueber mindestens ``MIN_SPANNE_TAGE``
  Tage im Fenster; sonst steht der Artikel unter ``ohne_verlauf``, statt eine
  Zahl zu raten.
* **Je Einheit.** Bestand und Entnahmen zaehlen nur in der Vergleichseinheit des
  Artikels (``min_stock_unit``, sonst ``default_unit``), nie ueber Einheiten
  summiert; dieselbe Regel wie beim Mindestbestand (``StatsService.low_stock``).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.domain import normalise_unit
from app.models import Platz, Product, StockEntry, Verlauf
from app.planbar import platz_ist_streng

MIN_ENTNAHMEN = 3
MIN_SPANNE_TAGE = 7


def _zeit(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _platz_id(text: str | None) -> int | None:
    try:
        return int(text) if text not in (None, "") else None
    except ValueError:
        return None


def kellerentnahmen(db: Session, seit: datetime) -> dict[int, list[tuple[datetime, float, str]]]:
    """Je Produkt die Kellerentnahmen seit ``seit``: (Zeitpunkt, Menge, Einheit)."""
    zeilen = list(db.execute(
        select(Verlauf).where(Verlauf.ziel == "posten", Verlauf.feld == "platz_id",
                              Verlauf.am >= seit.replace(tzinfo=None))
        .order_by(Verlauf.am, Verlauf.id)
    ).scalars())
    if not zeilen:
        return {}
    plaetze = {p.id: p for p in db.execute(select(Platz)).scalars()}
    streng = {pid: platz_ist_streng(p) for pid, p in plaetze.items()}

    def im_keller(text: str | None) -> bool:
        pid = _platz_id(text)
        return pid is not None and streng.get(pid, False)

    je_posten: dict[int, list[datetime]] = defaultdict(list)
    for z in zeilen:
        raus, rein = im_keller(z.alt), im_keller(z.neu)
        if raus and not rein:
            je_posten[z.ziel_id].append(_zeit(z.am))
        elif rein and not raus and je_posten.get(z.ziel_id):
            je_posten[z.ziel_id].pop()  # zurueckgenommen oder wieder eingelagert
    ids = [pid for pid, zeiten in je_posten.items() if zeiten]
    if not ids:
        return {}
    posten = {e.id: e for e in db.execute(
        select(StockEntry).where(StockEntry.id.in_(ids))).scalars()}
    aus: dict[int, list[tuple[datetime, float, str]]] = defaultdict(list)
    for pid in ids:
        e = posten.get(pid)
        if e is None:  # geloescht: die Menge ist nicht mehr bekannt
            continue
        menge = e.eingangsmenge if e.eingangsmenge else e.quantity
        for t in je_posten[pid]:
            aus[e.product_id].append((t, float(menge), normalise_unit(e.unit or "")))
    for liste in aus.values():
        liste.sort()
    return dict(aus)


def vorratstage(db: Session, tage: int = 90, bereich: str | None = None,
                jetzt: datetime | None = None) -> dict:
    jetzt = jetzt or datetime.now(timezone.utc)
    entnahmen = kellerentnahmen(db, jetzt - timedelta(days=tage))
    stmt = select(Product).where(Product.min_stock.is_not(None), Product.min_stock > 0)
    if bereich:
        stmt = stmt.where(Product.bereich == bereich)
    essentials = list(db.execute(stmt.order_by(Product.name)).scalars())
    bestand: dict[tuple[int, str], float] = defaultdict(float)
    for e in db.execute(
        select(StockEntry).options(joinedload(StockEntry.platz))
        .where(StockEntry.quantity > 0, StockEntry.platz_id.is_not(None),
               StockEntry.product_id.in_([p.id for p in essentials] or [-1]))
    ).scalars():
        if platz_ist_streng(e.platz):
            bestand[(e.product_id, normalise_unit(e.unit or ""))] += e.quantity

    je_artikel, ohne_verlauf = [], []
    for p in essentials:
        einheit = normalise_unit(p.min_stock_unit or p.default_unit or "")
        im_keller = round(bestand.get((p.id, einheit), 0.0), 2)
        zuege = [(t, m) for t, m, u in entnahmen.get(p.id, []) if u == einheit]
        spanne = (zuege[-1][0] - zuege[0][0]).total_seconds() / 86400 if zuege else 0.0
        if len(zuege) < MIN_ENTNAHMEN or spanne < MIN_SPANNE_TAGE:
            ohne_verlauf.append({"product_id": p.id, "product_name": p.name,
                                 "keller_bestand": im_keller, "unit": einheit,
                                 "entnahmen": len(zuege)})
            continue
        je_tag = sum(m for _t, m in zuege[1:]) / spanne
        je_artikel.append({
            "product_id": p.id, "product_name": p.name, "keller_bestand": im_keller,
            "unit": einheit, "tagesverbrauch": round(je_tag, 3),
            "vorratstage": round(im_keller / je_tag, 1), "entnahmen": len(zuege),
        })
    je_artikel.sort(key=lambda z: (z["vorratstage"], z["product_name"]))
    return {
        "tage_analysiert": tage,
        "kleinster": je_artikel[0] if je_artikel else None,
        "je_artikel": je_artikel,
        "ohne_verlauf": ohne_verlauf,
    }
