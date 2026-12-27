"""Elektronik-/eBay-Asset routes."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.domain import DomainError
from app.logging import get_logger
from app.models import Sache
from app.schemas import (
    VerlaufEintragOut,
    AbgangIn,
    BildOut,
    VerleihenIn,
    ElectronicAssetCreate,
    ElectronicAssetOut,
    ElectronicAssetUpdate,
    MarketValueUpdateOut,
    Page,
    PortfolioCategoryOut,
    PortfolioOut,
    PortfolioResaleOut,
    TitelAendernIn,
)
from app.services.electronics import (
    ElectronicAssetService,
    lange_verliehen,
    lange_vermisst,
    verkauf_empfohlen,
    verliehen_seit,
    vermisst_seit,
)
from app.services import erkennung, fotos, medien, verkaufsstelle
from app.services.marktdienst import refresh_market_value
from app.services.plaetze import ortstext, pfad
from app.services.sachen import isbn13, ist_strichcode
from app.services.verlauf import eintraege as verlauf_eintraege

router = APIRouter(prefix="/api/electronics", tags=["electronics"])
logger = get_logger(__name__)

MAX_PAGE_LIMIT = 500


def _seit(db: Session, assets: list[Sache]) -> dict[int, datetime]:
    """Seit wann vermisst oder verliehen, je Sache (beides schliesst sich aus)."""
    return {**vermisst_seit(db, assets), **verliehen_seit(db, assets)}


def _asset_out(asset: Sache, seit: dict[int, datetime] | None = None) -> ElectronicAssetOut:
    am = (seit or {}).get(asset.id)
    vermisst = am if asset.verbleib == "vermisst" else None
    verliehen = am if asset.verbleib == "verliehen" else None
    return ElectronicAssetOut(
        vermisst_seit=vermisst,
        ausbuchen_vorschlagen=lange_vermisst(vermisst),
        verliehen_an=asset.verliehen_an,
        verliehen_seit=verliehen,
        mahnen=lange_verliehen(verliehen),
        id=asset.id,
        kennung=asset.kennung,
        name=asset.name,
        titel_id=asset.titel_id,
        teil=asset.teil,
        edition=asset.edition,
        einband=asset.einband,
        medium=asset.medium,
        medientyp=asset.medientyp,
        category=asset.category,
        brand=asset.brand,
        model=asset.model,
        serial=asset.serial,
        barcode=asset.barcode,
        condition=asset.condition,
        status=asset.status,
        bereich=asset.bereich,
        location=ortstext(asset.platz),
        platz_id=asset.platz_id,
        platz_kennung=asset.platz.kennung if asset.platz else None,
        platz_pfad=pfad(asset.platz),
        verbleib=asset.verbleib,
        shopfloor_grund=asset.shopfloor_grund,
        abgang=asset.abgang,
        abgang_am=asset.abgang_am,
        erloes=asset.erloes,
        abgang_plattform=asset.abgang_plattform,
        marktdienst=asset.marktdienst,
        marktdienst_grund=verkaufsstelle.warum_nicht(asset),
        usage_status=asset.usage_status,
        in_active_use=asset.in_active_use,
        purchase_date=asset.purchase_date,
        purchase_price=asset.purchase_price,
        purchase_source=asset.purchase_source,
        purchase_url=asset.purchase_url,
        warranty_end=asset.warranty_end,
        estimated_resale_value=asset.estimated_resale_value,
        market_value_eur=asset.market_value_eur,
        market_value_at=asset.market_value_at,
        effective_market_value=asset.effective_market_value,
        resale_confidence=asset.resale_confidence,
        sell_decision=asset.sell_decision,
        sell_reason=asset.sell_reason,
        desired_min_profit=asset.desired_min_profit,
        manual_pin=bool(asset.manual_pin),
        estimated_profit=asset.estimated_profit,
        ebay_item_id=asset.ebay_item_id,
        ebay_watch_query=asset.ebay_watch_query,
        external_refs=asset.external_refs,
        notes=asset.notes,
        foto=asset.foto,
        bilder=[BildOut(platz=p, name=n, datei=asset.bilder.get(p))
                for p, n in fotos.plaetze_von(asset)],
        discs=asset.discs,
        discs_fehlen=asset.discs_fehlen,
        vollstaendigkeit=asset.vollstaendigkeit,
        einkauf_id=asset.einkauf_id,
        created_at=asset.created_at,
        updated_at=asset.updated_at,
    )


@router.get("", response_model=Page[ElectronicAssetOut])
def list_assets(
    q: str | None = None,
    status: str | None = None,
    category: str | None = None,
    sell_decision: str | None = None,
    bereich: str = Query("technik", max_length=20),
    abgegangen: bool = False,
    titel_offen: bool = False,
    offset: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=MAX_PAGE_LIMIT),
    db: Session = Depends(get_db),
):
    svc = ElectronicAssetService(db)
    assets, total = svc.list_all(
        bereich=bereich,
        abgegangen=abgegangen,
        titel_offen=titel_offen,
        q=q,
        status=status,
        category=category,
        sell_decision=sell_decision,
        offset=offset,
        limit=limit,
    )
    seit = _seit(db, assets)
    return Page[ElectronicAssetOut](
        items=[_asset_out(a, seit) for a in assets],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/portfolio", response_model=PortfolioOut)
def portfolio(db: Session = Depends(get_db)):
    """Wertsachen-Portfolio: Kennzahlen + Kategorien + Verkaufsempfehlungen.

    Ersetzt die saganta assets-App (Super-App-Merge Phase 3). Marktwert =
    effective_market_value (marktdienst-Median, Fallback manueller Schätzwert).
    """
    svc = ElectronicAssetService(db)
    assets, _total = svc.list_all(offset=0, limit=MAX_PAGE_LIMIT)

    market_total = 0.0
    valued = 0
    purchase_total = 0.0
    delta = 0.0
    delta_count = 0
    cats: dict[str, PortfolioCategoryOut] = {}
    recs: list[PortfolioResaleOut] = []

    for a in assets:
        mv = a.effective_market_value
        if mv is not None:
            market_total += mv
            valued += 1
        if a.purchase_price is not None:
            purchase_total += a.purchase_price
        if mv is not None and a.purchase_price is not None:
            delta += mv - a.purchase_price
            delta_count += 1

        cat = a.category or "Ohne Kategorie"
        entry = cats.get(cat)
        if entry is None:
            entry = PortfolioCategoryOut(category=cat, count=0, market_value=0.0)
            cats[cat] = entry
        entry.count += 1
        entry.market_value += mv or 0.0

        # Empfehlung: nicht in aktiver Nutzung, nicht gepinnt, Wert über Threshold
        if verkauf_empfohlen(a):
            recs.append(
                PortfolioResaleOut(
                    asset_id=a.id,
                    name=a.name,
                    market_value_eur=mv,
                    reason=a.sell_reason
                    or f"Marktwert {mv:.0f} EUR, nicht in aktiver Nutzung",
                )
            )

    recs.sort(key=lambda r: r.market_value_eur or 0, reverse=True)
    return PortfolioOut(
        total_assets=len(assets),
        market_value_total=round(market_total, 2),
        valued_count=valued,
        purchase_total=round(purchase_total, 2),
        delta_vs_purchase=round(delta, 2),
        delta_count=delta_count,
        categories=sorted(cats.values(), key=lambda c: c.category),
        resale_recommendations=recs,
    )


@router.post("/{asset_id}/refresh-market-value", response_model=MarketValueUpdateOut)
def refresh_asset_market_value(
    asset_id: int,
    force: bool = Query(False),
    db: Session = Depends(get_db),
):
    svc = ElectronicAssetService(db)
    asset = svc.get(asset_id)
    if not asset:
        raise DomainError("Elektronik-Asset nicht gefunden", {"asset_id": asset_id})
    result = refresh_market_value(asset, force=force)
    db.commit()
    db.refresh(asset)
    return MarketValueUpdateOut(
        asset_id=asset.id,
        market_value_eur=asset.market_value_eur,
        market_value_at=asset.market_value_at,
        samples=result.samples,
        from_cache=result.from_cache,
    )


@router.get("/{asset_id}/verlauf", response_model=list[VerlaufEintragOut])
def verlauf(asset_id: int, db: Session = Depends(get_db)):
    """Jede Aenderung an der Sache, neueste zuerst (seit 2026-11-21, `services/verlauf.py`)."""
    if not ElectronicAssetService(db).get(asset_id):
        raise DomainError("Elektronik-Asset nicht gefunden", {"asset_id": asset_id})
    return [VerlaufEintragOut(**e) for e in verlauf_eintraege(db, asset_id)]


@router.get("/{asset_id}", response_model=ElectronicAssetOut)
def get_asset(asset_id: int, db: Session = Depends(get_db)):
    svc = ElectronicAssetService(db)
    asset = svc.get(asset_id)
    if not asset:
        raise DomainError("Elektronik-Asset nicht gefunden", {"asset_id": asset_id})
    return _asset_out(asset, _seit(db, [asset]))


@router.post("", response_model=ElectronicAssetOut, status_code=201)
def create_asset(body: ElectronicAssetCreate, db: Session = Depends(get_db)):
    svc = ElectronicAssetService(db)
    asset = svc.create(body)
    db.commit()
    db.refresh(asset)
    return _asset_out(asset)


@router.put("/{asset_id}", response_model=ElectronicAssetOut)
def update_asset(asset_id: int, body: ElectronicAssetUpdate, db: Session = Depends(get_db)):
    svc = ElectronicAssetService(db)
    asset = svc.update(asset_id, body)
    db.commit()
    db.refresh(asset)
    verkaufsstelle.nachziehen(db, asset)
    if asset.bereich == medien.BEREICH:
        medien.anstossen()
    return _asset_out(asset)


@router.post("/{asset_id}/abgang", response_model=ElectronicAssetOut)
def abgang_buchen(asset_id: int, body: AbgangIn, db: Session = Depends(get_db)):
    """Verkauft oder Weg (Stufe 7a). Die Zeile bleibt, sie faellt aus den Listen."""
    asset = ElectronicAssetService(db).abgang(
        asset_id, body.abgang, am=body.am, erloes=body.erloes, plattform=body.plattform)
    db.commit()
    db.refresh(asset)
    verkaufsstelle.nachziehen(db, asset)
    return _asset_out(asset)


@router.delete("/{asset_id}/abgang", response_model=ElectronicAssetOut)
def abgang_zuruecknehmen(asset_id: int, db: Session = Depends(get_db)):
    asset = ElectronicAssetService(db).abgang_zuruecknehmen(asset_id)
    db.commit()
    db.refresh(asset)
    return _asset_out(asset)


@router.post("/{asset_id}/verleihen", response_model=ElectronicAssetOut)
def verleihen(asset_id: int, body: VerleihenIn, db: Session = Depends(get_db)):
    """Verliehen an einen Kontakt (Stufe 7b). Nur die Kennung, nie ein Name;
    der Platz bleibt, damit „zurueck" weiss, wohin die Sache gehoert."""
    asset = ElectronicAssetService(db).verleihen(asset_id, body.an)
    db.commit()
    db.refresh(asset)
    if asset.bereich == medien.BEREICH:
        medien.anstossen()
    return _asset_out(asset, _seit(db, [asset]))


@router.post("/{asset_id}/zurueck", response_model=ElectronicAssetOut)
def zurueckbekommen(asset_id: int, db: Session = Depends(get_db)):
    """Die verliehene Sache ist wieder da: an ihren Platz, ohne Platz auf den Shopfloor."""
    asset = ElectronicAssetService(db).zurueckbekommen(asset_id)
    db.commit()
    db.refresh(asset)
    if asset.bereich == medien.BEREICH:
        medien.anstossen()
    return _asset_out(asset)


@router.post("/marktdienst/abgleich")
def marktdienst_abgleich(db: Session = Depends(get_db)):
    """Rueckmeldungen der Verkaufsstelle holen. Die Seite ruft das beim Oeffnen
    (Owner 2026-11-09: kein Hintergrundlauf)."""
    ergebnis = verkaufsstelle.abgleichen(db)
    db.commit()
    return ergebnis | {"adresse": settings.MARKTDIENST_WEB_URL}


@router.post("/{asset_id}/marktdienst", response_model=ElectronicAssetOut)
def marktdienst_uebergeben(asset_id: int, db: Session = Depends(get_db)):
    """Knopf „zu Marktdienst": dort fuehrt der Owner Plattform, Preis und Verkauf."""
    asset = verkaufsstelle.uebergeben(db, asset_id)
    db.commit()
    db.refresh(asset)
    return _asset_out(asset)


@router.post("/{asset_id}/verkaufen", response_model=ElectronicAssetOut)
def verkaufen(asset_id: int, db: Session = Depends(get_db)):
    """Knopf „Verkaufen“, auch vor dem Einlagern (Shopfloor, Einbuchen)."""
    asset = verkaufsstelle.verkaufen(db, asset_id)
    db.commit()
    db.refresh(asset)
    return _asset_out(asset)


@router.delete("/{asset_id}/marktdienst", response_model=ElectronicAssetOut)
def marktdienst_zurueckziehen(asset_id: int, db: Session = Depends(get_db)):
    asset = verkaufsstelle.zurueckziehen(db, asset_id)
    db.commit()
    db.refresh(asset)
    return _asset_out(asset)


@router.post("/{asset_id}/titel", response_model=ElectronicAssetOut)
def titel_aendern(asset_id: int, body: TitelAendernIn, db: Session = Depends(get_db)):
    """Titel nachtraeglich aendern; bei Filmen ueber den medien-Katalog."""
    asset, meldung = ElectronicAssetService(db).titel_aendern(asset_id, body.name, body.titel_id, body.tt)
    if body.tt and asset.barcode and ist_strichcode(asset.barcode) and not isbn13(asset.barcode):
        # Gelernt wie beim Einbuchen: dieser Strichcode ist dieses Werk (auch fuers Telefon).
        erkennung.merken(db, asset.barcode, "buchung", body.tt, asset.name)
    db.commit()
    if meldung is not None:
        # Erst nach dem Commit: scheitert medien hier, haengt der naechste
        # Spiegel das Exemplar trotzdem um, nur die alte Dublette bleibt stehen.
        try:
            antwort = medien.umhaengen(**meldung)
            if antwort.get("titel") and antwort["titel"] != asset.name:
                ElectronicAssetService(db).get(asset_id).name = antwort["titel"]
                db.commit()
        except DomainError as fehler:
            logger.warning("medien_umhaengen_fehlgeschlagen", kennung=asset.kennung, grund=str(fehler))
        medien.anstossen()
    db.refresh(asset)
    return _asset_out(asset)


@router.delete("/{asset_id}", status_code=204)
def delete_asset(asset_id: int, db: Session = Depends(get_db)):
    svc = ElectronicAssetService(db)
    asset = svc.get(asset_id)
    if asset and asset.marktdienst in verkaufsstelle.AKTIV:
        # Sonst stuende in Marktdienst ein Inserat fuer eine Sache, die es hier nicht gibt.
        raise DomainError(f"{asset.kennung} liegt in Marktdienst, erst dort zurückziehen.", {})
    war_medien = bool(asset and asset.bereich == medien.BEREICH)
    svc.delete(asset_id)
    db.commit()
    if war_medien:
        medien.anstossen()
