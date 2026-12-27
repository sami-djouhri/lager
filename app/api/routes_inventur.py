"""Inventur je Platz (Stufe 8): anlegen, Bestaetigungsliste, je Abweichung entscheiden.

Regeln und Tabelle der Abweichungsarten in app/services/inventur.py.
"""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import begin_immediate, get_db
from app.domain import DomainError
from app.models import Inventur
from app.services.inventur import InventurService
from app.services.plaetze import pfad

router = APIRouter(prefix="/api/inventur", tags=["inventur"])


class GezaehlterPostenIn(BaseModel):
    id: int
    menge: float = Field(ge=0, le=1_000_000)


class FachIn(BaseModel):
    """Ein Fach im Gang (seit 2026-11-21). Aus der App kann statt der Nummer die
    Kennung des Schritts kommen, der das Fach im Keller benannt hat (`schritt`)."""
    platz_id: int | None = None
    schritt: str | None = Field(None, max_length=80)
    stuecke: list[str] = Field(default_factory=list, max_length=2000)
    posten: list[GezaehlterPostenIn] = Field(default_factory=list, max_length=2000)


class InventurIn(BaseModel):
    platz_id: int
    # Gescannte Codes: S-Etikett, Seriennummer oder Strichcode der Sorte.
    stuecke: list[str] = Field(default_factory=list, max_length=2000)
    posten: list[GezaehlterPostenIn] = Field(default_factory=list, max_length=2000)
    # Mehrere Faecher unter `platz_id` in einem Gang (Regal, Raum); leer = nur der Platz.
    faecher: list[FachIn] | None = Field(None, max_length=200)

    def faecher_liste(self) -> list[dict] | None:
        if self.faecher is None:
            return None
        aus = []
        for f in self.faecher:
            if f.platz_id is None:
                raise DomainError("Ein Fach ohne Nummer", {"schritt": f.schritt})
            aus.append({"platz_id": f.platz_id, "stuecke": f.stuecke,
                        "posten": [p.model_dump() for p in f.posten]})
        return aus


class EntscheidungIn(BaseModel):
    entscheidung: str  # uebernehmen | verwerfen


class AbweichungOut(BaseModel):
    nr: int
    art: str
    ziel: str
    ziel_id: int
    name: str
    soll: str | float | None = None
    ist: str | float | None = None
    vorschlag: dict = {}
    status: str
    # Nur bei einer Inventur ueber mehrere Faecher: in welchem Fach.
    fach_id: int | None = None
    fach: str | None = None


class InventurOut(BaseModel):
    id: int
    platz_id: int
    platz_kennung: str
    platz_pfad: str
    zustand: str
    begonnen_am: datetime
    erledigt_am: datetime | None
    erwartet_sachen: int
    erwartet_posten: int
    gesehen_stuecke: int
    gezaehlt_posten: int
    # Gezaehlte Faecher (1 = nur der Platz selbst).
    faecher: int = 1
    offen: int
    abweichungen: list[AbweichungOut]


def _out(inv: Inventur) -> InventurOut:
    gesehen = json.loads(inv.gesehen_json)
    abweichungen = json.loads(inv.abweichungen_json)
    return InventurOut(
        id=inv.id, platz_id=inv.platz_id, platz_kennung=inv.platz.kennung, platz_pfad=pfad(inv.platz),
        zustand=inv.zustand, begonnen_am=inv.begonnen_am, erledigt_am=inv.erledigt_am,
        erwartet_sachen=int(gesehen.get("erwartet_sachen", 0)),
        erwartet_posten=int(gesehen.get("erwartet_posten", 0)),
        gesehen_stuecke=len(gesehen.get("stuecke", [])),
        gezaehlt_posten=len(gesehen.get("posten", [])),
        faecher=len(gesehen.get("faecher") or [inv.platz_id]),
        offen=sum(1 for a in abweichungen if a["status"] == "offen"),
        abweichungen=[AbweichungOut(**a) for a in abweichungen],
    )


@router.post("", response_model=InventurOut, status_code=201)
def anlegen(body: InventurIn, db: Session = Depends(get_db)):
    svc = InventurService(db)
    with begin_immediate(db):
        inv = svc.anlegen(body.platz_id, body.stuecke, [p.model_dump() for p in body.posten],
                          body.faecher_liste())
    return _out(inv)


@router.get("", response_model=list[InventurOut])
def liste(offen: bool = True, db: Session = Depends(get_db)):
    return [_out(i) for i in InventurService(db).liste(nur_offen=offen)]


@router.get("/{inventur_id}", response_model=InventurOut)
def eine(inventur_id: int, db: Session = Depends(get_db)):
    return _out(InventurService(db).get(inventur_id))


@router.post("/{inventur_id}/abweichung/{nr}", response_model=InventurOut)
def entscheiden(inventur_id: int, nr: int, body: EntscheidungIn, db: Session = Depends(get_db)):
    svc = InventurService(db)
    with begin_immediate(db):
        inv = svc.entscheiden(inventur_id, nr, body.entscheidung)
    return _out(inv)


@router.post("/{inventur_id}/verwerfen", response_model=InventurOut)
def verwerfen(inventur_id: int, db: Session = Depends(get_db)):
    svc = InventurService(db)
    with begin_immediate(db):
        inv = svc.verwerfen(inventur_id)
    return _out(inv)
