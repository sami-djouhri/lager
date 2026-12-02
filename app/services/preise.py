"""Preis-Auswertung: Ausgaben je Monat, Verlust in Euro, Preis je Produkt, Erloese.

Aufgabe 177 (offen seit Stufe 4, 2026-11-01): die Preise werden seit dem
Einbuch-Lauf erfasst, gezeigt wurde bis zum 2026-11-14 nichts.

Drei Regeln, damit die Zahlen nicht nach Messung aussehen, wo keine ist:

* **Ausgaben** eines Einkaufs sind sein ``gesamt``. Fehlt er, zaehlen die
  Einzelpreise der Dinge daran (``aus_einzelpreisen``), und ``einkaeufe_ohne_betrag``
  sagt, wie oft das vorkam. Posten und Sachen mit Preis, aber ohne Einkauf
  (``POST /api/stock`` mit ``preis``, alte Sachen) zaehlen mit ihrem eigenen Datum.
* **Verlust in Euro** gibt es nur fuer eine Verlustbuchung (weggeworfen,
  abgelaufen) an einem Posten mit ``preis`` und ``eingangsmenge`` in einer
  vergleichbaren Einheit. Alles andere steht in ``verlust_ohne_preis`` als Zahl
  der Ereignisse, nicht als geratener Betrag.
* **Preis je Produkt** vergleicht nur Posten gleicher Basiseinheit (1 kg = 1000 g,
  ``app.domain``). Ein Produkt ohne Posten mit Preis fehlt in der Liste.

Erloese stammen aus Sachen mit ``abgang = verkauft`` (Stufe 7a), gegen ihren
Kaufpreis gestellt. Das Zeitfenster sind die letzten ``monate`` Kalendermonate
samt dem laufenden; leere Monate stehen mit 0 drin, damit eine Reihe entsteht.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import normalise_amount
from app.models import ConsumptionEvent, Einkauf, Product, Sache, StockEntry
from app.services.stats import VERLUST_GRUENDE


def monat_von(d: date | datetime | None) -> str | None:
    return None if d is None else f"{d.year:04d}-{d.month:02d}"


def monate_bis(heute: date, anzahl: int) -> list[str]:
    """Die letzten ``anzahl`` Monate, aeltester zuerst, der laufende als letzter."""
    jahr, monat = heute.year, heute.month
    reihe: list[str] = []
    for _ in range(anzahl):
        reihe.append(f"{jahr:04d}-{monat:02d}")
        monat -= 1
        if monat == 0:
            jahr, monat = jahr - 1, 12
    return list(reversed(reihe))


class PreisAuswertung:
    def __init__(self, db: Session, heute: date | None = None):
        self.db = db
        self.heute = heute or date.today()

    def auswerten(self, bereich: str | None = None, monate: int = 12) -> dict:
        reihe = monate_bis(self.heute, monate)
        im_fenster = set(reihe)
        je_monat: dict[str, dict] = {
            m: {"monat": m, "ausgaben": 0.0, "einkaeufe": 0, "verlust": 0.0,
                "erloese": 0.0, "verkaeufe": 0}
            for m in reihe
        }
        je_kette: dict[str, dict] = defaultdict(lambda: {"ausgaben": 0.0, "einkaeufe": 0})
        ohne_betrag = 0
        aus_einzelpreisen = 0.0

        # --- Ausgaben -------------------------------------------------------
        stmt = select(Einkauf)
        if bereich:
            stmt = stmt.where(Einkauf.bereich == bereich)
        einkaeufe = self.db.execute(stmt).scalars().all()
        einkauf_ids = [e.id for e in einkaeufe]
        posten_am_einkauf: dict[int, float] = defaultdict(float)
        sachen_am_einkauf: dict[int, float] = defaultdict(float)
        if einkauf_ids:
            for p in self.db.execute(
                select(StockEntry).where(StockEntry.einkauf_id.in_(einkauf_ids))
            ).scalars():
                posten_am_einkauf[p.einkauf_id] += p.preis or 0.0
            for s in self.db.execute(
                select(Sache).where(Sache.einkauf_id.in_(einkauf_ids))
            ).scalars():
                sachen_am_einkauf[s.einkauf_id] += s.purchase_price or 0.0
        for e in einkaeufe:
            m = monat_von(e.am)
            if m not in im_fenster:
                continue
            if e.gesamt is not None:
                betrag = e.gesamt
            else:
                betrag = posten_am_einkauf[e.id] + sachen_am_einkauf[e.id]
                ohne_betrag += 1
                aus_einzelpreisen += betrag
            je_monat[m]["ausgaben"] += betrag
            je_monat[m]["einkaeufe"] += 1
            if e.kette:
                je_kette[e.kette]["ausgaben"] += betrag
                je_kette[e.kette]["einkaeufe"] += 1

        # Posten mit Preis, aber ohne Einkauf: eigenes Datum, eigener Betrag.
        stmt = (
            select(StockEntry)
            .join(Product, StockEntry.product_id == Product.id)
            .where(StockEntry.einkauf_id.is_(None), StockEntry.preis.is_not(None))
        )
        if bereich:
            stmt = stmt.where(Product.bereich == bereich)
        for p in self.db.execute(stmt).scalars():
            m = monat_von(p.purchase_date or p.created_at)
            if m in im_fenster:
                je_monat[m]["ausgaben"] += p.preis or 0.0
        stmt = select(Sache).where(Sache.einkauf_id.is_(None), Sache.purchase_price.is_not(None))
        if bereich:
            stmt = stmt.where(Sache.bereich == bereich)
        for s in self.db.execute(stmt).scalars():
            m = monat_von(s.purchase_date or s.created_at)
            if m in im_fenster:
                je_monat[m]["ausgaben"] += s.purchase_price or 0.0

        # --- Verlust in Euro -----------------------------------------------
        stmt = (
            select(ConsumptionEvent, StockEntry, Product)
            .join(StockEntry, ConsumptionEvent.stock_entry_id == StockEntry.id)
            .join(Product, StockEntry.product_id == Product.id)
            .where(ConsumptionEvent.reason.in_(VERLUST_GRUENDE))
        )
        if bereich:
            stmt = stmt.where(Product.bereich == bereich)
        verlust_ohne_preis = 0
        verlust_je_produkt: dict[tuple[int, str], dict] = {}
        for ev, p, produkt in self.db.execute(stmt).all():
            m = monat_von(ev.consumed_at)
            if m not in im_fenster:
                continue
            euro = _verlust_euro(ev, p)
            if euro is None:
                verlust_ohne_preis += 1
                continue
            je_monat[m]["verlust"] += euro
            menge, einheit = normalise_amount(ev.amount, ev.unit)
            z = verlust_je_produkt.setdefault((produkt.id, einheit), {
                "product_id": produkt.id, "product_name": produkt.name, "unit": einheit,
                "euro": 0.0, "menge": 0.0, "ereignisse": 0,
            })
            z["euro"] += euro
            z["menge"] += menge
            z["ereignisse"] += 1

        # --- Preis je Produkt ----------------------------------------------
        stmt = (
            select(StockEntry, Product, Einkauf)
            .join(Product, StockEntry.product_id == Product.id)
            .outerjoin(Einkauf, StockEntry.einkauf_id == Einkauf.id)
            .where(StockEntry.preis.is_not(None), StockEntry.preis > 0,
                   StockEntry.eingangsmenge.is_not(None), StockEntry.eingangsmenge > 0)
            .order_by(StockEntry.created_at.desc(), StockEntry.id.desc())
        )
        if bereich:
            stmt = stmt.where(Product.bereich == bereich)
        je_produkt: dict[tuple[int, str], dict] = {}
        for p, produkt, einkauf in self.db.execute(stmt).all():
            menge, einheit = normalise_amount(p.eingangsmenge, p.unit)
            je_einheit = p.preis / menge
            z = je_produkt.setdefault((produkt.id, einheit), {
                "product_id": produkt.id, "product_name": produkt.name, "unit": einheit,
                "letzter": je_einheit, "tiefst": je_einheit, "hoechst": je_einheit,
                "_summe": 0.0, "posten": 0, "tiefste_kette": None, "_tiefst_kette_preis": None,
            })
            z["tiefst"] = min(z["tiefst"], je_einheit)
            z["hoechst"] = max(z["hoechst"], je_einheit)
            z["_summe"] += je_einheit
            z["posten"] += 1
            if einkauf is not None and einkauf.kette and (
                z["_tiefst_kette_preis"] is None or je_einheit < z["_tiefst_kette_preis"]
            ):
                z["_tiefst_kette_preis"] = je_einheit
                z["tiefste_kette"] = einkauf.kette
        preis_je_produkt = []
        for z in je_produkt.values():
            preis_je_produkt.append({
                "product_id": z["product_id"], "product_name": z["product_name"],
                "unit": z["unit"], "posten": z["posten"],
                "letzter": round(z["letzter"], 6), "tiefst": round(z["tiefst"], 6),
                "hoechst": round(z["hoechst"], 6),
                "mittel": round(z["_summe"] / z["posten"], 6),
                "tiefste_kette": z["tiefste_kette"],
            })
        preis_je_produkt.sort(key=lambda z: z["product_name"].lower())

        # --- Erloese ---------------------------------------------------------
        stmt = select(Sache).where(Sache.abgang == "verkauft")
        if bereich:
            stmt = stmt.where(Sache.bereich == bereich)
        erloese: list[dict] = []
        for s in self.db.execute(stmt).scalars():
            m = monat_von(s.abgang_am)
            if m not in im_fenster:
                continue
            erloes = s.erloes or 0.0
            je_monat[m]["erloese"] += erloes
            je_monat[m]["verkaeufe"] += 1
            erloese.append({
                "id": s.id, "name": s.name, "am": s.abgang_am, "erloes": round(erloes, 2),
                "kaufpreis": None if s.purchase_price is None else round(s.purchase_price, 2),
                "plattform": s.abgang_plattform,
            })
        erloese.sort(key=lambda z: (z["am"] or date.min, z["id"]), reverse=True)

        monate_aus = [
            {k: (round(v, 2) if isinstance(v, float) else v) for k, v in z.items()}
            for z in je_monat.values()
        ]
        verluste = sorted(verlust_je_produkt.values(), key=lambda z: z["euro"], reverse=True)
        return {
            "monate": monate_aus,
            "ausgaben_gesamt": round(sum(z["ausgaben"] for z in je_monat.values()), 2),
            "verlust_gesamt": round(sum(z["verlust"] for z in je_monat.values()), 2),
            "erloese_gesamt": round(sum(z["erloese"] for z in je_monat.values()), 2),
            "einkaeufe_ohne_betrag": ohne_betrag,
            "aus_einzelpreisen": round(aus_einzelpreisen, 2),
            "verlust_ohne_preis": verlust_ohne_preis,
            "je_kette": sorted(
                ({"kette": k, "ausgaben": round(v["ausgaben"], 2), "einkaeufe": v["einkaeufe"]}
                 for k, v in je_kette.items()),
                key=lambda z: z["ausgaben"], reverse=True,
            ),
            "verlust_je_produkt": [
                {**z, "euro": round(z["euro"], 2), "menge": round(z["menge"], 2)} for z in verluste
            ],
            "preis_je_produkt": preis_je_produkt,
            "erloese": erloese,
        }


def _verlust_euro(ev: ConsumptionEvent, p: StockEntry) -> float | None:
    """Was die verlorene Menge gekostet hat, oder None, wenn das nicht zu sagen ist."""
    if p.preis is None or not p.eingangsmenge or p.eingangsmenge <= 0:
        return None
    eingang, einheit_p = normalise_amount(p.eingangsmenge, p.unit)
    menge, einheit_e = normalise_amount(ev.amount, ev.unit)
    if einheit_p != einheit_e or eingang <= 0:
        return None
    return p.preis / eingang * menge
