"""Shopping list + Forecast routes."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import ForecastItemOut, ShoppingSuggestionOut
from app.services.shopping import ShoppingService, forecast as forecast_service

router = APIRouter(tags=["shopping"])


@router.get("/api/shopping-list", response_model=list[ShoppingSuggestionOut])
def shopping_list(
    analysis_days: int = Query(30, ge=1, le=365),
    expiring_within_days: int = Query(7, ge=1, le=60),
    db: Session = Depends(get_db),
):
    svc = ShoppingService(db)
    return svc.suggestions(
        analysis_days=analysis_days,
        expiring_within_days=expiring_within_days,
    )


@router.get("/api/forecast", response_model=list[ForecastItemOut])
def forecast(
    days: int = Query(14, ge=1, le=365),
    kind: str = Query("expire", pattern="^(expire|run_out)$"),
    db: Session = Depends(get_db),
):
    return forecast_service(db, days=days, kind=kind)
