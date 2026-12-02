"""Werkstatt-Material (Stufe 6): Dinge je Fach, einbuchen Zeile um Zeile.

Regeln in `app/services/werkstatt.py`. Gesucht wird ueber `/api/suche`, das
alle Sachen kennt; geloescht wird in den Papierkorb wie jede Sache.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Sache
from app.services import werkstatt
from app.services.electronics import ElectronicAssetService
from app.services.plaetze import pfad

router = APIRouter(prefix="/api/werkstatt", tags=["werkstatt"])


class WerkstattDingOut(BaseModel):
    id: int
    name: str
    platz_id: int | None = None


class WerkstattFachOut(BaseModel):
    """Ein Fach mit seinen Dingen; `platz_id` leer = noch ohne Fach."""
    platz_id: int | None = None
    kennung: str | None = None
    pfad: str = ""
    dinge: list[WerkstattDingOut]


class WerkstattOut(BaseModel):
    faecher: list[WerkstattFachOut]
    anzahl: int


class WerkstattEinbuchenIn(BaseModel):
    # Das Fach als Nummer (Auswahl im Web) oder als gescanntes Etikett `L-004`.
    platz_id: int | None = None
    platz_kennung: str | None = Field(None, max_length=20)
    namen: list[str] = Field(..., min_length=1, max_length=werkstatt.HOECHSTENS_ZEILEN)


class WerkstattEinbuchenOut(BaseModel):
    neu: list[WerkstattDingOut]
    # Lag im selben Fach schon, nicht noch einmal angelegt.
    schon_da: list[str]
    pfad: str = ""


class WerkstattAendernIn(BaseModel):
    name: str | None = Field(None, max_length=200)
    platz_id: int | None = None
    platz_kennung: str | None = Field(None, max_length=20)


def _ding(s: Sache) -> WerkstattDingOut:
    return WerkstattDingOut(id=s.id, name=s.name, platz_id=s.platz_id)


@router.get("", response_model=WerkstattOut)
def liste(db: Session = Depends(get_db)):
    """Alle Dinge nach Fach. „Ohne Fach" steht vorn: das ist die Arbeit, die
    ansteht (wie der Shopfloor). Danach die Faecher nach Pfad."""
    faecher: dict[int | None, WerkstattFachOut] = {}
    for s in werkstatt.dinge(db):
        fach = faecher.get(s.platz_id)
        if fach is None:
            fach = faecher[s.platz_id] = WerkstattFachOut(
                platz_id=s.platz_id, kennung=s.platz.kennung if s.platz else None,
                pfad=pfad(s.platz), dinge=[])
        fach.dinge.append(_ding(s))
    geordnet = sorted(faecher.values(), key=lambda f: (f.platz_id is not None, f.pfad.lower()))
    return WerkstattOut(faecher=geordnet, anzahl=sum(len(f.dinge) for f in geordnet))


@router.post("", response_model=WerkstattEinbuchenOut, status_code=201)
def einbuchen(body: WerkstattEinbuchenIn, db: Session = Depends(get_db)):
    platz = werkstatt.platz_waehlen(db, body.platz_id, body.platz_kennung)
    neu, schon_da = werkstatt.anlegen(db, body.namen, platz)
    db.commit()
    return WerkstattEinbuchenOut(neu=[_ding(s) for s in neu], schon_da=schon_da, pfad=pfad(platz))


@router.put("/{ding_id}", response_model=WerkstattDingOut)
def aendern(ding_id: int, body: WerkstattAendernIn, db: Session = Depends(get_db)):
    felder = {k: getattr(body, k) for k in body.model_fields_set}
    s = werkstatt.aendern(db, ding_id, felder)
    db.commit()
    return _ding(s)


@router.delete("/{ding_id}", status_code=204)
def loeschen(ding_id: int, db: Session = Depends(get_db)):
    """In den Papierkorb wie jede Sache (30 Tage, kommt mit dem Fach zurueck)."""
    werkstatt.holen(db, ding_id)
    ElectronicAssetService(db).delete(ding_id)
    db.commit()
