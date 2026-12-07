"""Product routes: CRUD + search, dazu das eine Foto je Produkt (0022)."""

import time
from collections.abc import Callable

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.domain import DomainError
from app.models import Product
from app.services import fotos
from app.services.plaetze import protokolliere
from app.schemas import Page, ProductCreate, ProductOut, ProductUpdate
from app.services.products import ProductService

MAX_PAGE_LIMIT = 500

router = APIRouter(prefix="/api/products", tags=["products"])


# ----- helpers -----

def _product_out(p: Product) -> ProductOut:
    return ProductOut(
        id=p.id,
        name=p.name,
        bereich=p.bereich,
        barcode=p.barcode,
        category=p.category,
        default_unit=p.default_unit,
        nutrition_per_100=p.nutrition_per_100,
        typical_pack_sizes=p.typical_pack_sizes,
        shelf_life_type=p.shelf_life_type,
        shelf_life_days_default=p.shelf_life_days_default,
        image_url=p.image_url,
        foto=p.foto,
        synonyms=p.synonyms,
        min_stock=p.min_stock,
        min_stock_unit=p.min_stock_unit,
        max_stock=p.max_stock,
    )


# ----- routes -----

@router.get("", response_model=Page[ProductOut])
def list_products(
    q: str | None = None,
    category: str | None = None,
    bereich: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=MAX_PAGE_LIMIT),
    db: Session = Depends(get_db),
):
    svc = ProductService(db)
    if q:
        products, total = svc.search(q, offset=offset, limit=limit, bereich=bereich)
    else:
        products, total = svc.list_all(
            category=category, offset=offset, limit=limit, bereich=bereich
        )
    return Page[ProductOut](
        items=[_product_out(p) for p in products],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/{product_id}", response_model=ProductOut)
def get_product(product_id: int, db: Session = Depends(get_db)):
    svc = ProductService(db)
    product = svc.get(product_id)
    if not product:
        from app.domain import DomainError
        raise DomainError("Produkt nicht gefunden", {"product_id": product_id})
    return _product_out(product)


@router.post("", response_model=ProductOut, status_code=201)
def create_product(body: ProductCreate, db: Session = Depends(get_db)):
    svc = ProductService(db)
    product = svc.create(body)
    db.commit()
    db.refresh(product)
    return _product_out(product)


@router.put("/{product_id}", response_model=ProductOut)
def update_product(product_id: int, body: ProductUpdate, db: Session = Depends(get_db)):
    svc = ProductService(db)
    product = svc.update(product_id, body)
    db.commit()
    db.refresh(product)
    return _product_out(product)


@router.delete("/{product_id}", status_code=204)
def delete_product(product_id: int, db: Session = Depends(get_db)):
    svc = ProductService(db)
    svc.delete(product_id)
    db.commit()


def _produkt(db: Session, product_id: int) -> Product:
    p = ProductService(db).get(product_id)
    if p is None:
        raise DomainError("Produkt nicht gefunden", {"product_id": product_id})
    return p


@router.post("/{product_id}/foto", response_model=ProductOut)
async def foto_hochladen(product_id: int, request: Request, db: Session = Depends(get_db)):
    """Rohes JPEG im Koerper, wie `/api/sachen/{id}/foto`. Ersetzt das bisherige."""
    angekuendigt = request.headers.get("content-length")
    if angekuendigt and angekuendigt.isdigit() and int(angekuendigt) > fotos.MAX_BYTES:
        raise DomainError(f"Bild zu groß ({int(angekuendigt) // 1024} KB, "
                          f"erlaubt {fotos.MAX_BYTES // 1024} KB)", {})
    return foto_speichern(db, product_id, await request.body())


def foto_speichern(db: Session, product_id: int, rohdaten: bytes,
                   vor_commit: Callable[[], None] | None = None) -> ProductOut:
    """Gemeinsam fuer die Route und den Postausgang (`vor_commit` wie im Lauf)."""
    try:
        fotos.pruefen(rohdaten)
    except fotos.UngueltigesBild as fehler:
        raise DomainError(str(fehler), {}) from fehler
    p = _produkt(db, product_id)
    alt = p.foto
    name = fotos.speichern(p.id, rohdaten, int(time.time() * 1000), art="produkt")
    p.foto = name
    protokolliere(db, "produkt", p.id, "foto", alt, name)
    try:
        if vor_commit:
            vor_commit()
        db.commit()
    except Exception:
        fotos.loeschen(name)
        raise
    if alt and alt != name:
        fotos.loeschen(alt)
    db.refresh(p)
    return _product_out(p)


@router.get("/{product_id}/foto")
def foto_zeigen(product_id: int, db: Session = Depends(get_db)):
    pfad = fotos.datei(_produkt(db, product_id).foto)
    if not pfad:
        raise DomainError("Kein Foto", {"product_id": product_id})
    return FileResponse(pfad, media_type="image/jpeg", headers={
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=604800",
    })


@router.delete("/{product_id}/foto", status_code=204)
def foto_entfernen(product_id: int, db: Session = Depends(get_db)):
    foto_weg(db, product_id)
    return Response(status_code=204)


def foto_weg(db: Session, product_id: int, vor_commit: Callable[[], None] | None = None) -> ProductOut:
    p = _produkt(db, product_id)
    alt = p.foto
    if vor_commit:
        vor_commit()
    if alt:
        protokolliere(db, "produkt", p.id, "foto", alt, None)
        p.foto = None
    db.commit()
    fotos.loeschen(alt)
    db.refresh(p)
    return _product_out(p)
