"""Das Bewegungsjournal: was wann ins Haus kam, wohin es ging, was ging (seit 2026-11-30).

Wunsch „richtiges Lagerverwaltungssystem“ (Aufgabe 59caf43a), Teil 2.
Keine eigene Tabelle: das Journal liest, was ohnehin gebucht wird.

* Eingang Vorrat: ``stock_entry.created_at``; Nachbuchungen auf denselben
  Posten aus dem Verlauf (``feld="quantity"``, nur nach oben).
* Abgang Vorrat: ``consumption_event`` (verbraucht, weggeworfen, abgelaufen …;
  ``reason=inventur`` ist eine Korrektur, kein Verlust).
* Eingang Sache: ``sache.created_at``.
* Bewegungen und Abgaenge von Sachen, Umlagerungen von Posten: ``verlauf``.

Der Verlauf kennt Felder, nicht Buchungen. Einlagern einer Sache schreibt
``platz_id`` und ``verbleib`` in einem Zug; Zeilen derselben Sache, die weniger
als ``BUCHUNG_SEK`` auseinanderliegen, werden deshalb zu einer Bewegung.
Ein Platz wird zum Zeitpunkt der Bewegung genannt, nicht der heutige: der
Eingang eines spaeter umgelagerten Postens steht mit dem Platz von damals da.
Mengen werden nie summiert (verschiedene Einheiten), jede Zeile traegt ihre.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ABGAENGE, SHOPFLOOR_GRUENDE, ConsumptionEvent, Papierkorb, Platz, Product, Sache,
    StockEntry, Verlauf,
)
from app.services.plaetze import pfad

BUCHUNG_SEK = 2.0
ARTEN = ("eingang", "abgang", "bewegung", "korrektur")
VERBRAUCH = {"verbraucht": "Verbraucht", "weggeworfen": "Weggeworfen", "abgelaufen": "Abgelaufen"}
SHOPFLOOR = "Shopfloor"


def _zahl(text: str | None) -> float | None:
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None


def _id(text: str | None) -> int | None:
    return int(text) if text is not None and text.isdigit() else None


class _Plaetze:
    """Platznummern lesbar, auch geloeschte (mit ihrer Kennung aus dem Loeschvermerk)."""

    def __init__(self, db: Session):
        self.db = db
        self.bekannt: dict[int, str] = {}

    def laden(self, ids: set[int]) -> None:
        ids = ids - set(self.bekannt)
        if not ids:
            return
        for p in self.db.execute(select(Platz).where(Platz.id.in_(ids))).scalars():
            self.bekannt[p.id] = f"{p.kennung} {pfad(p)}"
        fehlen = ids - set(self.bekannt)
        if fehlen:
            for z in self.db.execute(select(Verlauf).where(
                    Verlauf.ziel == "platz", Verlauf.feld == "geloescht",
                    Verlauf.ziel_id.in_(fehlen))).scalars():
                self.bekannt[z.ziel_id] = f"{z.alt} (gelöscht)" if z.alt else "gelöschter Platz"
        for i in ids - set(self.bekannt):
            self.bekannt[i] = "gelöschter Platz"

    def name(self, platz_id: int | None, leer: str = SHOPFLOOR) -> str:
        return leer if platz_id is None else self.bekannt.get(platz_id, "gelöschter Platz")


def _platz_damals(wechsel: list[Verlauf], jetzt: int | None, t: datetime) -> int | None:
    """Platz zum Zeitpunkt ``t`` aus den ``platz_id``-Zeilen (aufsteigend sortiert)."""
    vorher = [z for z in wechsel if z.am <= t]
    if vorher:
        return _id(vorher[-1].neu)
    if wechsel:
        return _id(wechsel[0].alt)
    return jetzt


def _gruppen(zeilen: list[Verlauf]) -> list[list[Verlauf]]:
    """Zeilen eines Ziels (aufsteigend) zu Buchungen buendeln.

    Ein Feld, das in der Buchung schon steht, beginnt eine neue: zwei schnelle
    Aenderungen hintereinander (vermisst, dann gefunden) bleiben zwei.
    """
    aus: list[list[Verlauf]] = []
    for z in zeilen:
        if (aus and (z.am - aus[-1][-1].am).total_seconds() < BUCHUNG_SEK
                and z.feld not in {v.feld for v in aus[-1]}):
            aus[-1].append(z)
        else:
            aus.append([z])
    return aus


def bewegungen(db: Session, *, tage: int = 30, bereich: str | None = None,
               art: str | None = None, grenze: int = 300,
               jetzt: datetime | None = None) -> dict:
    jetzt = jetzt or datetime.utcnow()
    seit = jetzt - timedelta(days=tage)
    plaetze = _Plaetze(db)
    roh: list[dict] = []

    # --- Verlauf im Zeitraum, plus alle Platzwechsel der betroffenen Ziele ---
    verlauf = db.execute(
        select(Verlauf).where(Verlauf.ziel.in_(("posten", "sache")), Verlauf.am >= seit)
        .order_by(Verlauf.am, Verlauf.id)
    ).scalars().all()
    eingaenge = db.execute(
        select(StockEntry).where(StockEntry.created_at >= seit)
    ).scalars().all()
    verbrauch = db.execute(
        select(ConsumptionEvent).where(ConsumptionEvent.consumed_at >= seit)
    ).scalars().all()
    neue_sachen = db.execute(select(Sache).where(Sache.created_at >= seit)).scalars().all()

    posten_ids = ({z.ziel_id for z in verlauf if z.ziel == "posten"}
                  | {e.id for e in eingaenge} | {c.stock_entry_id for c in verbrauch})
    sachen_ids = {z.ziel_id for z in verlauf if z.ziel == "sache"} | {s.id for s in neue_sachen}

    posten = {e.id: e for e in db.execute(
        select(StockEntry).where(StockEntry.id.in_(posten_ids))).scalars()} if posten_ids else {}
    produkte = {p.id: p for p in db.execute(select(Product).where(
        Product.id.in_({e.product_id for e in posten.values()})))
        .scalars()} if posten else {}
    sachen = {s.id: s for s in db.execute(
        select(Sache).where(Sache.id.in_(sachen_ids))).scalars()} if sachen_ids else {}

    wechsel: dict[tuple[str, int], list[Verlauf]] = defaultdict(list)
    if posten_ids or sachen_ids:
        for z in db.execute(select(Verlauf).where(
                Verlauf.feld == "platz_id",
                ((Verlauf.ziel == "posten") & Verlauf.ziel_id.in_(posten_ids))
                | ((Verlauf.ziel == "sache") & Verlauf.ziel_id.in_(sachen_ids)))
                .order_by(Verlauf.am, Verlauf.id)).scalars():
            wechsel[(z.ziel, z.ziel_id)].append(z)

    # Namen geloeschter Ziele aus dem Papierkorb (30 Tage), sonst neutral.
    korb: dict[tuple[str, str], str] = {}
    fehlen_p = {str(i) for i in posten_ids - set(posten)}
    fehlen_s = {str(i) for i in sachen_ids - set(sachen)}
    if fehlen_p or fehlen_s:
        for k in db.execute(select(Papierkorb).where(
                Papierkorb.art.in_(("posten", "sache")),
                Papierkorb.alte_id.in_(fehlen_p | fehlen_s))).scalars():
            korb[(k.art, k.alte_id)] = k.titel

    def posten_kopf(pid: int) -> dict:
        e = posten.get(pid)
        p = produkte.get(e.product_id) if e else None
        return {"ziel": "posten", "ziel_id": pid,
                "name": p.name if p else korb.get(("posten", str(pid)), "gelöschter Posten"),
                "bereich": p.bereich if p else None,
                "unit": e.unit if e else None}

    def sache_kopf(sid: int) -> dict:
        s = sachen.get(sid)
        name = f"{s.kennung} {s.name}" if s else korb.get(("sache", str(sid)))
        return {"ziel": "sache", "ziel_id": sid, "name": name or "gelöschte Sache",
                "bereich": s.bereich if s else None, "unit": None}

    # Platznummern sammeln, damit sie in einem Zug lesbar werden.
    ids: set[int] = set()
    for z in verlauf:
        if z.feld == "platz_id":
            ids |= {i for i in (_id(z.alt), _id(z.neu)) if i is not None}
    for zs in wechsel.values():
        ids |= {i for z in zs for i in (_id(z.alt), _id(z.neu)) if i is not None}
    ids |= {e.platz_id for e in posten.values() if e.platz_id is not None}
    ids |= {s.platz_id for s in sachen.values() if s.platz_id is not None}
    plaetze.laden(ids)

    # --- Vorrat: Eingang -------------------------------------------------
    nachgebucht: dict[int, float] = defaultdict(float)
    for z in verlauf:
        if z.ziel == "posten" and z.feld == "quantity":
            alt, neu = _zahl(z.alt), _zahl(z.neu)
            if alt is not None and neu is not None and neu > alt:
                nachgebucht[z.ziel_id] += neu - alt
    for e in eingaenge:
        menge = None
        if e.eingangsmenge is not None:
            menge = round(e.eingangsmenge - nachgebucht.get(e.id, 0.0), 4)
            menge = menge if menge > 0 else None
        platz = _platz_damals(wechsel.get(("posten", e.id), []), e.platz_id, e.created_at)
        roh.append({**posten_kopf(e.id), "am": e.created_at, "art": "eingang",
                    "was": "Eingebucht", "menge": menge, "von": None,
                    "nach": plaetze.name(platz)})

    # --- Vorrat: Abgang --------------------------------------------------
    for c in verbrauch:
        e = posten.get(c.stock_entry_id)
        platz = _platz_damals(wechsel.get(("posten", c.stock_entry_id), []),
                              e.platz_id if e else None, c.consumed_at)
        inventur = c.reason == "inventur"
        roh.append({**posten_kopf(c.stock_entry_id), "unit": c.unit, "am": c.consumed_at,
                    "art": "korrektur" if inventur else "abgang",
                    "was": "Inventur: weniger gezählt" if inventur
                    else VERBRAUCH.get(c.reason, (c.reason or "Verbraucht").capitalize()),
                    "menge": c.amount, "von": plaetze.name(platz), "nach": None})

    # --- Verlauf: Posten und Sachen ---------------------------------------
    je_ziel: dict[tuple[str, int], list[Verlauf]] = defaultdict(list)
    for z in verlauf:
        je_ziel[(z.ziel, z.ziel_id)].append(z)

    for (ziel, zid), zeilen in je_ziel.items():
        for gruppe in _gruppen(zeilen):
            felder = {z.feld: z for z in gruppe}
            am = gruppe[0].am
            if ziel == "posten":
                kopf = posten_kopf(zid)
                if "geloescht" in felder:
                    roh.append({**kopf, "am": am, "art": "korrektur", "was": "Gelöscht",
                                "menge": _zahl(felder["geloescht"].alt), "von": None, "nach": None})
                    continue
                for feld, art_z, was in (("quantity", "eingang", "Nachgebucht"),
                                       ("inventur", "korrektur", "Inventur: mehr gezählt")):
                    z = felder.get(feld)
                    alt, neu = (_zahl(z.alt), _zahl(z.neu)) if z else (None, None)
                    # Weniger steht schon als Verbrauch im Journal.
                    if alt is not None and neu is not None and neu > alt:
                        roh.append({**kopf, "am": am, "art": art_z, "was": was,
                                    "menge": round(neu - alt, 4), "von": None, "nach": None})
                z = felder.get("platz_id")
                if z is not None:
                    alt, neu = _id(z.alt), _id(z.neu)
                    was = "Eingelagert" if alt is None else ("Herausgenommen" if neu is None
                                                             else "Umgelagert")
                    roh.append({**kopf, "am": am, "art": "bewegung", "was": was, "menge": None,
                                "von": plaetze.name(alt), "nach": plaetze.name(neu)})
                continue

            kopf = sache_kopf(zid)
            s = sachen.get(zid)
            if "geloescht" in felder:
                roh.append({**kopf, "am": am, "art": "korrektur", "was": "Gelöscht",
                            "menge": None, "von": None, "nach": None})
                continue
            if "abgang" in felder:
                neu = felder["abgang"].neu
                roh.append({**kopf, "am": am, "art": "abgang" if neu else "korrektur",
                            "was": ABGAENGE.get(neu, neu) if neu else "Abgang zurückgenommen",
                            "menge": None, "von": None, "nach": None})
            pz, vb = felder.get("platz_id"), felder.get("verbleib")
            platz_jetzt = _platz_damals(wechsel.get(("sache", zid), []),
                                        s.platz_id if s else None, gruppe[-1].am)
            if vb is not None:
                grund = felder.get("shopfloor_grund")
                if vb.neu == "vermisst":
                    was, von, nach = "Vermisst", plaetze.name(platz_jetzt, "kein Platz"), None
                elif vb.neu == "shopfloor":
                    g = SHOPFLOOR_GRUENDE.get(grund.neu) if grund and grund.neu else None
                    was = f"Herausgenommen: {g}" if g else "Herausgenommen"
                    von = plaetze.name(_id(pz.alt) if pz else platz_jetzt, "kein Platz")
                    nach = SHOPFLOOR
                else:
                    gefunden = vb.alt == "vermisst"
                    was = "Gefunden" if gefunden else "Eingelagert"
                    von = None if gefunden else SHOPFLOOR
                    nach = plaetze.name(platz_jetzt, "kein Platz")
                roh.append({**kopf, "am": am, "art": "korrektur" if was in ("Vermisst", "Gefunden")
                            else "bewegung", "was": was, "menge": None, "von": von, "nach": nach})
            elif pz is not None:
                roh.append({**kopf, "am": am, "art": "bewegung", "was": "Umgelagert",
                            "menge": None, "von": plaetze.name(_id(pz.alt), "kein Platz"),
                            "nach": plaetze.name(_id(pz.neu), "kein Platz")})

    # --- Sachen: Eingang ---------------------------------------------------
    for s in neue_sachen:
        platz = _platz_damals(wechsel.get(("sache", s.id), []), s.platz_id, s.created_at)
        roh.append({**sache_kopf(s.id), "am": s.created_at, "art": "eingang", "was": "Angelegt",
                    "menge": None, "von": None,
                    "nach": plaetze.name(platz) if platz is not None else SHOPFLOOR})

    if bereich:
        roh = [r for r in roh if r["bereich"] == bereich]
    zaehler = {a: sum(1 for r in roh if r["art"] == a) for a in ARTEN}
    if art:
        roh = [r for r in roh if r["art"] == art]
    roh.sort(key=lambda r: (r["am"], r["ziel"], r["ziel_id"]), reverse=True)
    return {"tage": tage, "seit": seit, "zaehler": zaehler,
            "gekuerzt": len(roh) > grenze, "eintraege": roh[:grenze]}
