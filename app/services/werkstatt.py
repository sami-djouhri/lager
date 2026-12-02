"""Werkstatt-Material (Stufe 6, Bauart `fundort`): wo ein Ding liegt, sonst nichts.

Owner 2026-11-01 (RICHTUNG.md): eine Zeile je Ding („Schrauben M6"), ohne
Menge, Wert und Verbleib-Pflicht, damit „wo ist …" das Ding findet und nicht nur
das Fach. Einbuchen heisst Fach scannen, dann Namen tippen, Zeile um Zeile; kein
Etikett am Ding.

Ein Werkstatt-Ding ist eine `sache` mit `bereich="werkstatt"`. Die Kennung
(`S-0001`) bekommt es trotzdem, weil die Spalte NOT NULL ist und eine Kennung
nie neu vergeben wird; gezeigt wird sie nirgends, gedruckt auch nicht. Dafuer
findet die Suche (`/api/suche`), der Platz und der Papierkorb es ohne eigenen Weg.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.domain import DomainError
from app.models import Platz, Sache
from app.services.plaetze import PlatzService, falte, protokolliere
from app.services.sachen import naechste_kennung

BEREICH = "werkstatt"
# Mehr Zeilen auf einmal tippt niemand; ein eingefuegter Roman waere ein Versehen.
HOECHSTENS_ZEILEN = 200


def platz_waehlen(db: Session, platz_id: int | None, platz_kennung: str | None) -> Platz | None:
    """Das Fach aus Nummer oder gescanntem Etikett; beides leer = noch kein Fach."""
    svc = PlatzService(db)
    if platz_kennung and platz_kennung.strip():
        platz = svc.per_kennung(platz_kennung)
        if platz is None:
            raise DomainError(f"Kein Platz mit der Kennung „{platz_kennung.strip()}“",
                              {"platz_kennung": platz_kennung})
        if platz_id is not None and platz.id != platz_id:
            raise DomainError("Platz-Nummer und Etikett nennen verschiedene Plätze", {})
        return platz
    if platz_id is not None:
        return svc.get(platz_id)
    return None


def _zeilen(namen: list[str]) -> list[str]:
    """Leere Zeilen fallen, Doppelte in derselben Eingabe zaehlen einmal."""
    aus: dict[str, str] = {}
    for n in namen:
        n = " ".join((n or "").split())
        if n:
            aus.setdefault(falte(n), n)
    return list(aus.values())


def dinge(db: Session) -> list[Sache]:
    return list(db.execute(
        select(Sache).options(joinedload(Sache.platz))
        .where(Sache.bereich == BEREICH, Sache.im_bestand())
        .order_by(Sache.name)
    ).scalars().all())


def anlegen(db: Session, namen: list[str], platz: Platz | None) -> tuple[list[Sache], list[str]]:
    """Legt je Zeile ein Ding an. Zurueck: die neuen Dinge und die Namen, die in
    diesem Fach schon lagen.

    Ein Name, der im selben Fach schon liegt, entsteht nicht ein zweites Mal:
    es gibt keine Menge, also waere die zweite Zeile nur ein Doppel, das in der
    Suche zweimal dasselbe Fach nennt. In einem anderen Fach darf er stehen
    (Schrauben M6 in der Werkbank und im Keller).
    """
    zeilen = _zeilen(namen)
    if not zeilen:
        raise DomainError("Mindestens ein Name", {})
    if len(zeilen) > HOECHSTENS_ZEILEN:
        raise DomainError(f"Höchstens {HOECHSTENS_ZEILEN} Zeilen auf einmal", {"zeilen": len(zeilen)})
    platz_id = platz.id if platz else None
    vorhanden = {falte(s.name) for s in dinge(db) if s.platz_id == platz_id}
    neu: list[Sache] = []
    schon_da: list[str] = []
    for name in zeilen:
        if falte(name) in vorhanden:
            schon_da.append(name)
            continue
        s = Sache(
            bereich=BEREICH,
            kennung=naechste_kennung(db),
            name=name[:200],
            platz_id=platz_id,
            # Eingebucht vor eingelagert: ohne Fach liegt es auf dem Shopfloor.
            verbleib="eingelagert" if platz_id else "shopfloor",
        )
        db.add(s)
        neu.append(s)
    db.flush()
    return neu, schon_da


def holen(db: Session, ding_id: int) -> Sache:
    s = db.execute(select(Sache).where(Sache.id == ding_id)).scalar_one_or_none()
    if s is None or s.bereich != BEREICH:
        raise DomainError("Werkstatt-Ding nicht gefunden", {"id": ding_id})
    if s.abgang is not None:
        raise DomainError(f"„{s.name}“ ist abgegangen", {"id": ding_id})
    return s


def aendern(db: Session, ding_id: int, felder: dict) -> Sache:
    """Name und Fach. `platz_id` auf `null` heisst „ohne Fach" (Shopfloor),
    fehlt das Feld, bleibt das Fach; deshalb nimmt die Route `model_fields_set`."""
    s = holen(db, ding_id)
    if "name" in felder:
        name = " ".join((felder["name"] or "").split())
        if not name:
            raise DomainError("Der Name darf nicht leer sein", {})
        if name != s.name:
            protokolliere(db, "sache", s.id, "name", s.name, name)
            s.name = name[:200]
    if "platz_id" in felder or "platz_kennung" in felder:
        platz = platz_waehlen(db, felder.get("platz_id"), felder.get("platz_kennung"))
        neu_id = platz.id if platz else None
        if neu_id != s.platz_id:
            protokolliere(db, "sache", s.id, "platz_id", s.platz_id, neu_id)
            s.platz_id = neu_id
        verbleib = "eingelagert" if neu_id else "shopfloor"
        if verbleib != s.verbleib:
            protokolliere(db, "sache", s.id, "verbleib", s.verbleib, verbleib)
            s.verbleib = verbleib
        s.shopfloor_grund = None
    db.flush()
    return s
