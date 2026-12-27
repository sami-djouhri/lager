"""Das Buecherregal (Owner 2026-11-15), Regeln in `app/services/buecher.py`."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import RegalOut
from app.services.buecher import regal

router = APIRouter(prefix="/api/buecher", tags=["buecher"])


@router.get("", response_model=RegalOut)
def buecherregal(db: Session = Depends(get_db)):
    return regal(db)
