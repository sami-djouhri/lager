"""Bewegungsjournal (app/services/journal.py). Leser: die Web-Seite ``/journal``."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.services.journal import bewegungen

router = APIRouter(prefix="/api/journal", tags=["journal"])


class BewegungOut(BaseModel):
    am: datetime
    art: str          # eingang | abgang | bewegung | korrektur
    was: str          # „Eingebucht“, „Umgelagert“, „Weggeworfen“ …
    ziel: str         # posten | sache
    ziel_id: int
    name: str
    bereich: str | None
    menge: float | None
    unit: str | None
    von: str | None
    nach: str | None


class JournalOut(BaseModel):
    tage: int
    seit: datetime
    zaehler: dict[str, int]
    gekuerzt: bool
    eintraege: list[BewegungOut]


@router.get("", response_model=JournalOut)
def journal(tage: int = Query(30, ge=1, le=366),
            bereich: str | None = Query(None, max_length=20),
            art: Literal["eingang", "abgang", "bewegung", "korrektur"] | None = None,
            grenze: int = Query(300, ge=1, le=1000),
            db: Session = Depends(get_db)):
    """Bewegungen der letzten ``tage``, neueste zuerst; ``zaehler`` gilt vor dem Filter ``art``."""
    return bewegungen(db, tage=tage, bereich=bereich, art=art, grenze=grenze)
