"""Pydantic In/Out schemas."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, Field, field_validator, model_validator

from app.domain import UNIT_SCALE, DomainError, validate_unit


def _scale_amount_with_unit(data: dict, amount_key: str, unit_key: str = "unit") -> dict:
    """Skaliert die Menge mit, wenn die Einheit ein Skalierungs-Alias ist (1 kg → 1000 g).

    Muss VOR der Unit-Normalisierung laufen (model_validator mode="before"),
    danach ist die Original-Einheit weg.
    """
    unit = data.get(unit_key)
    amount = data.get(amount_key)
    if isinstance(unit, str) and amount is not None:
        factor = UNIT_SCALE.get(unit.strip().lower())
        if factor is not None and isinstance(amount, (int, float)):
            data[amount_key] = amount * factor
    return data


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    offset: int
    limit: int


# ---------------------------------------------------------------------------
# Nutrition
# ---------------------------------------------------------------------------

class NutritionInfo(BaseModel):
    kcal: float = 0
    protein_g: float = 0
    carbs_g: float = 0
    fat_g: float = 0
    fiber_g: float = 0


# ---------------------------------------------------------------------------
# Product
# ---------------------------------------------------------------------------

def _normalise_unit_field(v: str | None) -> str | None:
    """Eingegebene Einheit pruefen und auf die Basiseinheit bringen (422 bei Unbekanntem)."""
    if v is None:
        return v
    try:
        return validate_unit(v)
    except DomainError as fehler:
        raise ValueError(fehler.message) from None


def _pruefe_einheit_feld(v: str | None) -> str | None:
    """Wie oben, laesst den Wert aber stehen.

    Fuer Felder, deren Menge der Dienst erst spaeter mit der Einheit skaliert
    (``normalise_amount``): wuerde hier schon aus "kg" ein "g", ginge der
    Faktor verloren und 1 kg wuerde als 1 g gebucht.
    """
    if v is None:
        return v
    _normalise_unit_field(v)
    return v


Packungsgroesse = Annotated[int, Field(gt=0, le=1_000_000)]


class ProductCreate(BaseModel):
    name: str = Field(..., max_length=200)
    bereich: str = Field("lebensmittel", max_length=20)
    barcode: str | None = Field(None, max_length=50)
    category: str | None = Field(None, max_length=100)
    default_unit: str = Field("g", max_length=20)
    nutrition_per_100: NutritionInfo | None = None
    typical_pack_sizes: list[Packungsgroesse] = Field(default_factory=list, max_length=50)
    shelf_life_type: str = Field("MHD", max_length=20)
    shelf_life_days_default: int | None = Field(None, ge=0, le=3650)
    image_url: str | None = Field(None, max_length=500)
    synonyms: list[str] = []
    min_stock: float | None = Field(None, ge=0, le=1_000_000)
    min_stock_unit: str | None = Field(None, max_length=20)
    max_stock: float | None = Field(None, ge=0, le=1_000_000)

    @model_validator(mode="before")
    @classmethod
    def _scale_min_stock(cls, data):
        if isinstance(data, dict):
            data = _scale_amount_with_unit(dict(data), "max_stock", "min_stock_unit")
            data = _scale_amount_with_unit(data, "min_stock", "min_stock_unit")
        return data

    _norm_default_unit = field_validator("default_unit", "min_stock_unit", mode="before")(
        _normalise_unit_field
    )


class ProductUpdate(BaseModel):
    name: str | None = Field(None, max_length=200)
    bereich: str | None = Field(None, max_length=20)
    barcode: str | None = Field(None, max_length=50)
    category: str | None = Field(None, max_length=100)
    default_unit: str | None = Field(None, max_length=20)
    nutrition_per_100: NutritionInfo | None = None
    typical_pack_sizes: list[Packungsgroesse] | None = Field(None, max_length=50)
    shelf_life_type: str | None = Field(None, max_length=20)
    shelf_life_days_default: int | None = None
    image_url: str | None = Field(None, max_length=500)
    synonyms: list[str] | None = None
    min_stock: float | None = Field(None, ge=0, le=1_000_000)
    min_stock_unit: str | None = Field(None, max_length=20)
    max_stock: float | None = Field(None, ge=0, le=1_000_000)

    @model_validator(mode="before")
    @classmethod
    def _scale_min_stock(cls, data):
        if isinstance(data, dict):
            data = _scale_amount_with_unit(dict(data), "max_stock", "min_stock_unit")
            if data.get("min_stock") is not None:
                data = _scale_amount_with_unit(data, "min_stock", "min_stock_unit")
        return data

    _norm_default_unit = field_validator("default_unit", "min_stock_unit", mode="before")(
        _normalise_unit_field
    )


class ProductOut(BaseModel):
    id: int
    name: str
    bereich: str = "lebensmittel"
    barcode: str | None
    category: str | None
    default_unit: str
    nutrition_per_100: NutritionInfo | None
    typical_pack_sizes: list[int]
    shelf_life_type: str
    shelf_life_days_default: int | None
    image_url: str | None
    # Eigenes Foto (Dateiname, 0022); ausgeliefert unter /api/products/{id}/foto.
    foto: str | None = None
    synonyms: list[str] = []
    min_stock: float | None = None
    min_stock_unit: str | None = None
    max_stock: float | None = None

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Stock
# ---------------------------------------------------------------------------

class StockEntryCreate(BaseModel):
    product_id: int
    quantity: float = Field(gt=0, le=1_000_000)
    unit: str = Field("g", max_length=20)
    mhd: date | None = None
    purchase_date: date | None = None
    # Lagerplatz; ohne beides liegt der Posten auf dem Shopfloor. `location`
    # ist der alte Ortstext (Lager-App 0.1.0) und wird auf einen Platz gelegt,
    # siehe `PlatzService.aus_ortstext`. `platz_id` gewinnt.
    platz_id: int | None = None
    location: str | None = Field(None, max_length=50)
    lot_note: str | None = Field(None, max_length=200)
    # Was die ganze eingebuchte Menge gekostet hat, freiwillig.
    preis: float | None = Field(None, ge=0, le=1_000_000)

    @model_validator(mode="before")
    @classmethod
    def _scale_quantity(cls, data):
        if isinstance(data, dict):
            data = _scale_amount_with_unit(data, "quantity")
        return data

    _norm_unit = field_validator("unit", mode="before")(_normalise_unit_field)


class StockEntryUpdate(BaseModel):
    quantity: float | None = Field(default=None, gt=0, le=1_000_000)
    unit: str | None = Field(None, max_length=20)
    mhd: date | None = None
    purchase_date: date | None = None
    # `platz_id: null` ausdruecklich gesetzt = zurueck auf den Shopfloor.
    platz_id: int | None = None
    location: str | None = Field(None, max_length=50)
    lot_note: str | None = Field(None, max_length=200)
    opened_at: date | None = None
    # `preis: null` ausdruecklich gesetzt = Preis entfernen.
    preis: float | None = Field(None, ge=0, le=1_000_000)

    @model_validator(mode="before")
    @classmethod
    def _scale_quantity(cls, data):
        # Nur skalieren, wenn quantity UND unit gemeinsam gesetzt werden:
        # eine Unit-Änderung allein darf die Bestandsmenge nicht anfassen.
        if isinstance(data, dict) and data.get("quantity") is not None:
            data = _scale_amount_with_unit(data, "quantity")
        return data

    _norm_unit = field_validator("unit", mode="before")(_normalise_unit_field)


class StockEntryOut(BaseModel):
    id: int
    product_id: int
    product_name: str = ""
    quantity: float
    unit: str
    mhd: date | None
    purchase_date: date | None
    # Name des Platzes, „nicht eingelagert" ohne Platz (alte Form, nie leer).
    location: str
    platz_id: int | None = None
    platz_kennung: str | None = None
    platz_pfad: str = ""
    days_until_expiry: int | None = None
    opened_at: date | None = None
    # Angebrochen markiert oder an einem Platz, der als angebrochen gilt
    # (app/planbar.py): zaehlt nicht fuer den Mindestbestand, geht nur ganz ab.
    angebrochen: bool = False
    preis: float | None = None
    eingangsmenge: float | None = None
    einkauf_id: int | None = None
    # Foto des Produkts (0022), Dateiname; Bild unter /api/products/{product_id}/foto.
    product_foto: str | None = None

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Consume
# ---------------------------------------------------------------------------

class ConsumeRequest(BaseModel):
    product_id: int
    amount: float = Field(gt=0, le=1_000_000)
    unit: str = Field("g", max_length=20)
    reason: str = Field("verbraucht", max_length=50)
    source: str = Field("manual", max_length=50)
    ref_type: str | None = Field(None, max_length=50)
    ref_id: int | None = None

    @model_validator(mode="before")
    @classmethod
    def _scale_amount(cls, data):
        if isinstance(data, dict):
            data = _scale_amount_with_unit(data, "amount")
        return data

    _norm_unit = field_validator("unit", mode="before")(_normalise_unit_field)


class ConsumeRecipeRequest(BaseModel):
    """Ein Rezept auf einmal ausbuchen.

    Quelle und Bezug stehen am Rezept, nicht an der ersten Zutat: vorher kam
    `source` der Zutat mit ihrer Vorgabe `manual` an, die Rezept-Vorgabe
    `mealprep` griff nie, und `ref_*` galten nur fuer die erste Zutat. Eine
    Zutat darf ihren Bezug weiterhin selbst nennen (z. B. eine andere
    Rezeptzeile), sonst erbt sie den des Rezepts.
    """

    ingredients: list[ConsumeRequest] = Field(min_length=1, max_length=200)
    source: str = Field("mealprep", max_length=50)
    ref_type: str | None = Field("recipe", max_length=50)
    ref_id: int | None = None


class AnbrechenRequest(BaseModel):
    """Gekocht in MealPrep (Owner 2026-11-14): je Produkt den aeltesten
    planbaren Posten als angebrochen markieren, statt eine Menge abzuziehen."""

    product_ids: list[int] = Field(min_length=1, max_length=100)
    source: str = Field("mealprep", max_length=50)


class AnbrechenOut(BaseModel):
    product_id: int
    # angebrochen | schon_angebrochen | kein_bestand
    ergebnis: str
    stock_entry_id: int | None = None


class AusbuchenSammelRequest(BaseModel):
    """Mehrere Posten ganz ausbuchen (Mehrfachauswahl im Bestand).

    Anders als `/consume` nennt der Aufruf Posten statt einer Menge je Produkt:
    wer drei abgelaufene Joghurts waehlt, meint genau diese drei und nicht die
    drei mit dem aeltesten MHD.
    """

    entry_ids: list[int] = Field(min_length=1, max_length=500)
    reason: Literal["verbraucht", "weggeworfen", "abgelaufen"] = "abgelaufen"
    source: str = Field("manual", max_length=50)


class ConsumptionEventOut(BaseModel):
    id: int
    stock_entry_id: int
    amount: float
    unit: str
    consumed_at: datetime
    reason: str
    source: str

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

class ExpiryForecastItem(BaseModel):
    product_name: str
    quantity: float
    unit: str
    mhd: date | None
    days_left: int | None
    urgency: str
    location: str


class ConsumptionByProduct(BaseModel):
    product_id: int
    product_name: str
    total_amount: float
    unit: str
    event_count: int


class WasteSummary(BaseModel):
    total_events: int
    total_amount: float
    by_product: list[ConsumptionByProduct]


class TurnoverResult(BaseModel):
    product_id: int
    product_name: str
    avg_daily: float
    unit: str
    days_analysed: int


class VorratstageArtikel(BaseModel):
    product_id: int
    product_name: str
    keller_bestand: float
    unit: str
    tagesverbrauch: float
    vorratstage: float
    entnahmen: int


class VorratstageOhneVerlauf(BaseModel):
    product_id: int
    product_name: str
    keller_bestand: float
    unit: str
    entnahmen: int


class VorratstageOut(BaseModel):
    """Wie lange der Kellerbestand reicht (Z1, Entscheid C, `app/services/vorratstage.py`)."""
    tage_analysiert: int
    kleinster: VorratstageArtikel | None
    je_artikel: list[VorratstageArtikel]
    ohne_verlauf: list[VorratstageOhneVerlauf]


class CategoryUnitWaste(BaseModel):
    """Verlustrechnung je Einheit: Mengen sind nur innerhalb einer Einheit addierbar."""

    unit: str
    consumed: float
    discarded: float
    waste_percent: float


class CategoryAnalyticsItem(BaseModel):
    """Kategoriesicht auf Verlust.

    Die Felder heissen seit dem 2026-10-24 anders als vorher, weil sich ihre
    Bedeutung geaendert hat: ``total_consumed`` summierte Gramm, Milliliter und
    Stueck zu einer Zahl und ``waste_percent`` kam aus einem Verhaeltnis von
    Anzahl zu Menge. Ein gleich benanntes Feld mit anderer Rechnung dahinter
    waere die schlechtere Wahl gewesen -- niemand prueft ein Feld nach, das es
    schon gab. Rechenweg und Belege: ``StatsService.get_category_analytics``.

    ``waste_percent`` traegt die Quote der Einheit mit der groessten Bewegung,
    ``waste_unit`` nennt sie. Ohne Buchung im Fenster ist die Quote 0.0 und
    ``waste_unit`` None -- das unterscheidet "nichts weggeworfen" von "nichts
    gemessen".
    """

    category: str
    active_items: int
    expired_in_stock: int
    waste_percent: float
    waste_unit: str | None = None
    events_total: int
    events_discarded: int
    by_unit: list[CategoryUnitWaste] = []


# ---------------------------------------------------------------------------
# Availability
# ---------------------------------------------------------------------------

class AvailabilityOut(BaseModel):
    product_id: int
    unit: str
    total: float


# ---------------------------------------------------------------------------
# Low Stock
# ---------------------------------------------------------------------------

class LowStockItem(BaseModel):
    product_id: int
    product_name: str
    current_stock: float
    min_stock: float
    min_stock_unit: str
    deficit: float
    # Foto des Produkts (0022), Dateiname; Bild unter /api/products/{product_id}/foto.
    product_foto: str | None = None


# ---------------------------------------------------------------------------
# Shopping List / Forecast
# ---------------------------------------------------------------------------

class ShoppingSuggestionOut(BaseModel):
    product_id: int
    product_name: str
    suggested_quantity: float
    unit: str
    reason: str
    current_stock: float


class ForecastItemOut(BaseModel):
    product_id: int
    product_name: str
    days_left: int
    quantity: float
    unit: str
    reason: str  # expire | run_out


# ---------------------------------------------------------------------------
# Electronic Assets
# ---------------------------------------------------------------------------

class ElectronicAssetCreate(BaseModel):
    name: str = Field(..., max_length=200)
    category: str | None = Field(None, max_length=100)
    brand: str | None = Field(None, max_length=100)
    model: str | None = Field(None, max_length=150)
    serial: str | None = Field(None, max_length=150)
    barcode: str | None = Field(None, max_length=50)
    condition: str = Field("Gut", max_length=50)
    status: str = Field("aktiv", max_length=50)
    platz_id: int | None = None
    # Alte Formen: Ortstext wird ein Platz, ein aktiver usage_status wird
    # Shopfloor-Grund „Im Einsatz". `shopfloor_grund` gewinnt.
    location: str | None = Field(None, max_length=80)
    usage_status: str | None = Field(None, max_length=50)
    shopfloor_grund: str | None = Field(None, max_length=30)
    purchase_date: date | None = None
    purchase_price: float | None = Field(None, ge=0)
    purchase_source: str | None = Field(None, max_length=100)
    purchase_url: str | None = Field(None, max_length=500)
    warranty_end: date | None = None
    estimated_resale_value: float | None = Field(None, ge=0)
    resale_confidence: str | None = Field(None, max_length=50)
    sell_decision: str = Field("behalten", max_length=50)
    sell_reason: str | None = Field(None, max_length=500)
    desired_min_profit: float | None = Field(None, ge=0)
    manual_pin: bool = False
    ebay_item_id: str | None = Field(None, max_length=100)
    ebay_watch_query: str | None = Field(None, max_length=200)
    external_refs: dict = {}
    notes: str | None = Field(None, max_length=2000)


class ElectronicAssetUpdate(BaseModel):
    name: str | None = Field(None, max_length=200)
    category: str | None = Field(None, max_length=100)
    brand: str | None = Field(None, max_length=100)
    model: str | None = Field(None, max_length=150)
    serial: str | None = Field(None, max_length=150)
    barcode: str | None = Field(None, max_length=50)
    condition: str | None = Field(None, max_length=50)
    status: str | None = Field(None, max_length=50)
    # Nur ausdruecklich gesetzte Felder wirken (`model_fields_set`), damit
    # `platz_id: null` und `shopfloor_grund: null` etwas bedeuten koennen.
    platz_id: int | None = None
    verbleib: str | None = Field(None, max_length=20)
    shopfloor_grund: str | None = Field(None, max_length=30)
    # Nur mit `verbleib="verliehen"`: Kennung des Kontakts (Stufe 7b).
    verliehen_an: str | None = Field(None, max_length=64)
    location: str | None = Field(None, max_length=80)
    usage_status: str | None = Field(None, max_length=50)
    purchase_date: date | None = None
    purchase_price: float | None = Field(None, ge=0)
    purchase_source: str | None = Field(None, max_length=100)
    purchase_url: str | None = Field(None, max_length=500)
    warranty_end: date | None = None
    estimated_resale_value: float | None = Field(None, ge=0)
    resale_confidence: str | None = Field(None, max_length=50)
    sell_decision: str | None = Field(None, max_length=50)
    sell_reason: str | None = Field(None, max_length=500)
    desired_min_profit: float | None = Field(None, ge=0)
    manual_pin: bool | None = None
    ebay_item_id: str | None = Field(None, max_length=100)
    ebay_watch_query: str | None = Field(None, max_length=200)
    external_refs: dict | None = None
    notes: str | None = Field(None, max_length=2000)
    # Nur Filme & Medien (Quittung im Einbuch-Lauf): ausdruecklich leer
    # geschickt heisst geleert, wie bei `platz_id`.
    teil: str | None = Field(None, max_length=80)
    edition: str | None = Field(None, max_length=80)
    einband: str | None = Field(None, max_length=30)
    medium: str | None = Field(None, max_length=30)
    # Nur Filme & Medien (seit 0014): Zahl der Discs und die Nummern der
    # fehlenden. `discs: null` oder 0 heisst „unbekannt“ (0, weil die Lager-App
    # ein null gar nicht erst schickt).
    discs: int | None = Field(None, ge=0, le=99)
    discs_fehlen: list[int] | None = Field(None, max_length=99)


class TitelAendernIn(BaseModel):
    """Titel eines Stuecks nachtraeglich aendern (Owner 2026-11-10).

    Filme & Medien: `titel_id` aus der Katalogsuche, sonst wird `name` in medien
    gesucht und bei Bedarf angelegt. Uebrige Bereiche: nur `name`.
    """

    name: str = Field("", max_length=200)
    titel_id: int | None = None
    tt: str | None = Field(None, max_length=12)


class BildOut(BaseModel):
    """Ein fester Bildplatz eines Stuecks; `datei` leer = noch kein Foto."""

    platz: str
    name: str
    datei: str | None = None


class VerleihenIn(BaseModel):
    """Stufe 7b: die Kennung eines Kontakts aus Saganta Kontakte, kein Name."""

    an: str = Field(..., min_length=1, max_length=64)


class AbgangIn(BaseModel):
    """Verkauft oder Weg (Stufe 7a). Ohne Datum gilt heute."""

    abgang: str = Field(..., max_length=20)
    am: date | None = None
    erloes: float | None = Field(None, ge=0)
    plattform: str | None = Field(None, max_length=60)


class ElectronicAssetOut(BaseModel):
    id: int
    kennung: str = ""
    name: str
    # Nur Filme & Medien
    titel_id: int | None = None
    teil: str | None = None
    edition: str | None = None
    einband: str | None = None
    medium: str | None = None
    medientyp: str | None = None
    category: str | None
    brand: str | None
    model: str | None
    serial: str | None
    barcode: str | None
    condition: str
    status: str
    bereich: str = "technik"
    location: str
    platz_id: int | None = None
    platz_kennung: str | None = None
    platz_pfad: str = ""
    verbleib: str
    shopfloor_grund: str | None = None
    # Stufe 7a: gesetzt nur in der Liste der Abgaenge (`?abgegangen=true`)
    abgang: str | None = None
    abgang_am: date | None = None
    erloes: float | None = None
    abgang_plattform: str | None = None
    # Verkaufsstelle: Stand dort und warum der Knopf aus ist (None = er darf).
    marktdienst: str | None = None
    marktdienst_grund: str | None = None
    # Nur bei Vermisstem: seit wann (aus dem Verlauf) und ob das Lager das
    # Ausbuchen vorschlaegt (`AUSBUCHEN_NACH_TAGEN`). Gebucht wird nie von selbst.
    vermisst_seit: datetime | None = None
    ausbuchen_vorschlagen: bool = False
    # Stufe 7b: Kennung des Kontakts (nie ein Name), seit wann (aus dem Verlauf)
    # und ob der Kachelsatz anmahnt (`MAHNEN_NACH_TAGEN`).
    verliehen_an: str | None = None
    verliehen_seit: datetime | None = None
    mahnen: bool = False
    usage_status: str
    in_active_use: bool
    purchase_date: date | None
    purchase_price: float | None
    purchase_source: str | None
    purchase_url: str | None
    warranty_end: date | None
    estimated_resale_value: float | None
    market_value_eur: float | None = None
    market_value_at: datetime | None = None
    effective_market_value: float | None = None
    resale_confidence: str | None
    sell_decision: str
    sell_reason: str | None
    desired_min_profit: float | None
    manual_pin: bool
    estimated_profit: float | None = None
    ebay_item_id: str | None
    ebay_watch_query: str | None
    external_refs: dict = {}
    notes: str | None
    # Dateiname des Fotos (wechselt mit jedem neuen Bild, taugt als Cache-Schluessel).
    foto: str | None = None
    # Alle Bildplaetze des Bereichs, „vorne“ zuerst (= `foto`).
    bilder: list[BildOut] = []
    discs: int | None = None
    discs_fehlen: list[int] = []
    vollstaendigkeit: str | None = None
    einkauf_id: int | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class MarketValueUpdateOut(BaseModel):
    asset_id: int
    market_value_eur: float | None
    market_value_at: datetime | None
    samples: int
    from_cache: bool


class PortfolioCategoryOut(BaseModel):
    category: str
    count: int
    market_value: float


class PortfolioResaleOut(BaseModel):
    asset_id: int
    name: str
    market_value_eur: float | None
    reason: str


class PortfolioOut(BaseModel):
    total_assets: int
    market_value_total: float
    valued_count: int
    purchase_total: float
    delta_vs_purchase: float
    delta_count: int
    categories: list[PortfolioCategoryOut]
    resale_recommendations: list[PortfolioResaleOut]


# ---------------------------------------------------------------------------
# Bereiche (Startseite)
# ---------------------------------------------------------------------------

class BereichSatzOut(BaseModel):
    # Fester Schluessel je Satzart (vorbei/bald/knapp/ruhig/leer/verkauf/stufe):
    # Tests vergleichen ihn statt des Wortlauts.
    schluessel: str
    text: str
    anzahl: int = 0
    blockiert: bool = False


class GrundOut(BaseModel):
    schluessel: str
    name: str


class BereichOut(BaseModel):
    schluessel: str
    name: str
    bauart: str
    frist: str | None = None
    orte: list[str] = []
    kategorien: list[str] = []
    bereit: bool
    # Shopfloor-Gruende des Bereichs (nur Sachen-Bereiche).
    gruende: list[GrundOut] = []
    satz: BereichSatzOut
    titel_verweis: str | None = None
    digital_verweis: str | None = None


# ---------------------------------------------------------------------------
# Plaetze und Shopfloor
# ---------------------------------------------------------------------------

class PlatzCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    art: str = Field(..., max_length=10)
    eltern_id: int | None = None
    inhalt: str | None = Field(None, max_length=2000)
    bereich: str | None = Field(None, max_length=20)
    kennung: str | None = Field(None, max_length=12)
    gilt_angebrochen: bool = False
    streng: bool = False


class PlatzReservierenIn(BaseModel):
    anzahl: int = Field(..., ge=1, le=60)


class PlatzUpdate(BaseModel):
    # Nur ausdruecklich gesetzte Felder wirken; `eltern_id` = umziehen.
    name: str | None = Field(None, max_length=120)
    eltern_id: int | None = None
    inhalt: str | None = Field(None, max_length=2000)
    bereich: str | None = Field(None, max_length=20)
    gilt_angebrochen: bool | None = None
    streng: bool | None = None


class PlatzOut(BaseModel):
    id: int
    kennung: str
    name: str
    art: str
    eltern_id: int | None
    pfad: str
    inhalt: str | None = None
    bereich: str | None = None
    gilt_angebrochen: bool = False
    streng: bool = False
    kinder: int = 0
    posten: int = 0
    sachen: int = 0


class PlatzDingOut(BaseModel):
    """Ein Ding an einem Platz oder auf dem Shopfloor: Posten oder Sache."""
    art: str  # "posten" oder "sache"
    id: int
    name: str
    bereich: str
    detail: str = ""
    platz_id: int | None = None
    platz_pfad: str = ""
    shopfloor_grund: str | None = None
    # Nur an Sachen: Etikett-Kennung `S-0001` und ob ein Foto da ist.
    kennung: str | None = None
    foto: str | None = None
    # Nur an Sachen: eingelagert, shopfloor oder vermisst (Stufe 7a).
    verbleib: str | None = None
    mhd: date | None = None
    # Nur an Posten: Produkt und dessen Foto (0022), Bild unter /api/products/{produkt_id}/foto.
    produkt_id: int | None = None
    produkt_foto: str | None = None
    barcode: str | None = None
    menge: float | None = None
    einheit: str | None = None
    packung: float | None = None


class VerlaufEintragOut(BaseModel):
    """Eine Aenderung an einer Sache, lesbar gemacht (`app/services/verlauf.py`)."""
    am: datetime
    feld: str
    was: str      # „Platz“, „Verbleib“, „Kaufpreis“ …
    alt: str | None = None
    neu: str | None = None


class SucheOut(BaseModel):
    """„Wo ist …" (`/api/suche`): Dinge und Plaetze, beide gekappt; `mehr` sagt, dass es weitergeht."""
    q: str
    dinge: list[PlatzDingOut]
    plaetze: list[PlatzOut]
    mehr: bool = False


class PlatzInhaltOut(BaseModel):
    platz: PlatzOut
    unterplaetze: list[PlatzOut]
    dinge: list[PlatzDingOut]


class ShopfloorGruppeOut(BaseModel):
    # Schluessel des Grundes, None = noch nicht eingelagert
    grund: str | None
    name: str
    dinge: list[PlatzDingOut]


class ShopfloorOut(BaseModel):
    gruppen: list[ShopfloorGruppeOut]
    anzahl: int


# ---------------------------------------------------------------------------
# Laeufe: Einbuchen, Lagern, Abschluss (Stufe 4)
# ---------------------------------------------------------------------------

class EinbuchenIn(BaseModel):
    """Ein Schritt im Einbuch-Lauf. Die Vorgabe (Platz, Zustand) gilt je Durchgang
    und kommt bei jedem Schritt mit; der Lauf selbst lebt im Browser."""
    bereich: str = Field(..., max_length=20)
    code: str | None = Field(None, max_length=150)
    # Name, wenn der Strichcode unbekannt ist oder es keinen gibt.
    name: str | None = Field(None, max_length=200)
    # Sachen: „bekannt" gesehen und trotzdem ein neues Stueck.
    bestaetigt: bool = False
    platz_id: int | None = None
    zustand: str | None = Field(None, max_length=30)
    lauf_posten: list[int] = Field(default_factory=list, max_length=2000)
    preis: float | None = Field(None, ge=0, le=1_000_000)
    # Vorrat: Antwort auf `menge_fehlt`, sonst leer (Packungsgroesse gewinnt).
    menge: float | None = Field(None, gt=0, le=1_000_000)
    einheit: str | None = Field(None, max_length=20)
    _einheit_pruefen = field_validator("einheit", mode="before")(_pruefe_einheit_feld)
    mhd: date | None = None
    # Kategorie aus dem Vorschlag (OpenFoodFacts) beim Anlegen eines Produkts.
    kategorie: str | None = Field(None, max_length=100)
    # Filme & Medien: gewaehlter Katalogtitel (sonst wird `name` in medien
    # gesucht bzw. angelegt), Vorgabe je Durchgang und was die Huelle sagt.
    titel_id: int | None = None
    # Der Katalogtitel zu `titel_id` (aus der Suche), `name` bleibt die Huelle.
    katalogtitel: str | None = Field(None, max_length=200)
    # Ein Werk aus dem Werk-Vault statt eines Katalogtitels (Suche mit `werke=1`).
    tt: str | None = Field(None, max_length=12)
    medium: str | None = Field(None, max_length=30)
    medientyp: str | None = Field(None, max_length=30)
    teil: str | None = Field(None, max_length=80)
    edition: str | None = Field(None, max_length=80)
    autor: str | None = Field(None, max_length=200)
    einband: str | None = Field(None, max_length=30)
    discs: int | None = Field(None, ge=1, le=60)
    haendlertitel: str | None = Field(None, max_length=300)
    # Ein Fach, das im Keller erst angelegt wurde (Etikett vorgedruckt): die Nummer
    # kennt die App noch nicht, nur die Kennung. `platz_id` gewinnt.
    platz_kennung: str | None = Field(None, max_length=12)


class VorschlagOut(BaseModel):
    name: str
    category: str | None = None
    quelle: str


class EinbuchenOut(BaseModel):
    # neu | mehr | bekannt | name_fehlt | wiedergesehen
    art: str
    posten: StockEntryOut | None = None
    sache: ElectronicAssetOut | None = None
    vorhanden: list[ElectronicAssetOut] = []
    vorschlag: VorschlagOut | None = None
    produkt_neu: bool = False
    # Wenn das Produkt in einem anderen Bereich gefuehrt wird als dem des Laufs.
    anderer_bereich: str | None = None
    code: str | None = None
    # Bei `menge_fehlt`: zu welchem Produkt die Menge fehlt
    produkt_id: int | None = None
    produkt_name: str | None = None
    produkt_einheit: str | None = None
    # Filme & Medien: medien war beim Einbuchen nicht erreichbar, der Titel
    # wird nachgetragen, sobald es wieder antwortet.
    titel_offen: bool = False
    # Bei `name_fehlt` nach einem Buch-Scan: warum die ISBN keinen Titel ergab.
    hinweis: str | None = None
    werk_waehlen: bool = False
    konvolut: bool = False


class LagernIn(BaseModel):
    # ein = nur Offenes einlagern, um = Eingelagertes umziehen, aus = auf den Shopfloor
    # (aus dem Keller, also unter `streng`: auf den Raum Wohnung, K3)
    richtung: str = Field(..., max_length=3)
    code: str = Field(..., min_length=1, max_length=150)
    platz_id: int | None = None
    grund: str | None = Field(None, max_length=30)
    # Antwort auf eine Rueckfrage: MHD (Vorrat) oder Zustand (Sachen).
    mhd: date | None = None
    # Antwort „ohne MHD" auf die MHD-Rueckfrage (ein leeres `mhd` heisst „nicht gefragt").
    ohne_mhd: bool = False
    zustand: str | None = Field(None, max_length=30)


class LagernOut(BaseModel):
    # platz | gebucht | welches | unbekannt
    art: str
    platz: PlatzOut | None = None
    ding: PlatzDingOut | None = None
    vorher_pfad: str = ""
    # Rueckfrage: welche MHDs bzw. Zustaende zur Wahl stehen
    mhds: list[date | None] = []
    zustaende: list[str] = []
    # Rueckfrage `grund_fehlt`: die Gruende aus dem Bereich des Stuecks
    gruende: list[str] = []
    bereich: str | None = None
    hinweis: str | None = None
    # Stand vor der Buchung, damit die Quittung sie zuruecknehmen kann.
    vorher_platz_id: int | None = None
    vorher_verbleib: str | None = None
    vorher_grund: str | None = None


class AuswahlEinlagernIn(BaseModel):
    """Vom Shopfloor angekreuzt, ohne Scan in ein Fach (seit 2026-11-28).

    Alles oder nichts wie `/api/stock/ausbuchen`: liegt ein Genanntes schon an
    einem Platz oder gibt es nicht mehr, wird nichts gebucht.
    """
    platz_id: int
    posten: list[int] = Field(default_factory=list, max_length=500)
    sachen: list[int] = Field(default_factory=list, max_length=500)


class AuswahlEinlagernOut(BaseModel):
    platz: PlatzOut
    # je Ding wie eine Quittungszeile des Lagern-Laufs, damit Zuruecknehmen
    # denselben Weg nimmt (`/api/laeufe/lagern/zuruecknehmen`)
    gebucht: list[LagernOut]


class ZuruecknehmenIn(BaseModel):
    """Eine Quittungszeile zuruecknehmen: genau eins von `posten_id` und `sache_id`.

    Im Lagern-Lauf kommt der Stand vor der Buchung mit (`vorher_*` aus
    `LagernOut`); im Einbuch-Lauf heisst Zuruecknehmen, dass das Ding wieder geht.
    """
    posten_id: int | None = None
    sache_id: int | None = None
    vorher_platz_id: int | None = None
    vorher_verbleib: str | None = Field(None, max_length=20)
    vorher_grund: str | None = Field(None, max_length=30)


class ZuruecknehmenOut(BaseModel):
    text: str
    ding: PlatzDingOut | None = None


class AbschlussIn(BaseModel):
    bereich: str = Field(..., max_length=20)
    posten: list[int] = Field(default_factory=list, max_length=2000)
    sachen: list[int] = Field(default_factory=list, max_length=2000)
    gesamt: float | None = Field(None, gt=0, le=1_000_000)
    laden: str | None = Field(None, max_length=100)
    # Eine der Ketten aus app/ketten.py (Logo antippen); leer = Sonstiger,
    # dann zaehlt ein Freitext mit Kettennamen trotzdem fuer die Kette.
    kette: str | None = Field(None, max_length=20)
    am: date | None = None


class EinkaufOut(BaseModel):
    id: int
    bereich: str
    am: date
    laden: str | None
    kette: str | None = None
    gesamt: float | None
    posten: int = 0
    sachen: int = 0
    # Summe der Einzelpreise und wie viele Dinge keinen haben
    einzelpreise: float = 0.0
    ohne_preis: int = 0
    # Sachen: verteilter Anteil je Sache (id -> Euro)
    verteilt: dict[int, float] = {}


class TitelTrefferOut(BaseModel):
    """Ein Titel aus dem medien-Katalog (Suche im Einbuch-Lauf).

    Mit `werke=1` auch Werke aus dem Werk-Vault, die noch nicht im Katalog
    stehen: dann ist `id` leer und `tt` gesetzt. Ohne den Schalter ist `id` immer
    da (aeltere Lager-Apps lesen sie als Zahl)."""
    id: int | None = None
    tt: str | None = None
    titel: str
    medientyp: str | None = None
    jahr: str | None = None


SCHRITT_ARTEN = ("einbuchen", "lagern", "abschluss",
                 "ausbuchen", "verbrauchen", "posten", "sache", "abgang", "marktdienst", "titel",
                 "foto", "foto_weg", "produkt_neu", "produkt", "produkt_weg",
                 "platz_neu",
                 "inventur",
                 "platz", "platz_weg",
                 "produkt_foto", "produkt_foto_weg",
                 "verkaufen",
                 "werkstatt", "werkstatt_ding", "werkstatt_weg",
                 "lagern_auswahl")


class SchrittIn(BaseModel):
    """Eine Buchung aus dem Postausgang. `anfrage` ist der Koerper, den die App
    sonst an `/api/laeufe/<art>` geschickt haette; beim Einbuchen zusaetzlich
    `lauf_schritte` (fruehere Schritte desselben Laufs statt Posten-Nummern),
    beim Abschluss `schritte` statt `posten`/`sachen`."""
    schluessel: str = Field(..., min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    art: str = Field(..., max_length=20)
    anfrage: dict[str, Any]
    gescannt_am: datetime | None = None


class PostausgangStandIn(BaseModel):
    """Was im Postausgang der App wartet (nach jedem Senden gemeldet)."""
    anzahl: int = Field(..., ge=0, le=100_000)
    aeltester_sekunden: int | None = Field(None, ge=0)


class SchrittAntwortIn(BaseModel):
    """Antwort auf eine Rueckfrage aus „Klaeren“: Felder, die in die gespeicherte
    Anfrage uebernommen werden (z. B. `name`, `tt`, `bestaetigt`, `mhd`)."""
    felder: dict[str, Any] = Field(default_factory=dict)


class SchrittOut(BaseModel):
    schluessel: str
    art: str
    # erledigt | klaeren | fehler | verworfen | wartet | laeuft
    status: str
    anfrage: dict[str, Any]
    antwort: dict[str, Any] | None = None
    meldung: str | None = None
    gescannt_am: datetime | None = None
    geaendert_am: datetime | None = None


class StrichcodeOut(BaseModel):
    """Strichcode -> Werk fuers Telefon (`/api/offline/strichcodes`)."""
    code: str
    tt: str
    titel: str | None = None
    jahr: int | None = None


class RegalBuchOut(BaseModel):
    """Ein Buch im Regal (seit 2026-11-15): Titel aus medien, Stueck aus dem Lager."""
    id: int
    kennung: str
    titel: str
    titel_id: int | None = None
    titel_offen: bool = False
    autor: str | None = None
    autor_sortiert: str | None = None
    jahr: int | str | None = None
    verlag: str | None = None
    auflage: str | None = None
    isbn: str | None = None
    einband: str | None = None
    zustand: str | None = None
    teil: str | None = None
    platz_id: int | None = None
    platz_pfad: str | None = None
    verbleib: str
    shopfloor_grund: str | None = None
    exemplare: int = 1
    digital: bool = False
    eingebucht: str | None = None


class RegalOut(BaseModel):
    anzahl: int
    titel: int
    ohne_platz: int
    titel_offen: int
    medien_aus: bool = False
    buecher: list[RegalBuchOut]


BON_ARTEN = ("ware", "pfand", "tuete", "rabatt")


class BonZeileIn(BaseModel):
    """Eine Zeile, wie der Leser der Kette sie aus dem e-Bon liest."""
    text: str = Field(..., min_length=1, max_length=120)
    # Zeilenbetrag in Euro (Anzahl x Einzelpreis); Rabatt und Leergut negativ.
    betrag: float = Field(..., ge=-10_000, le=10_000)
    anzahl: float = Field(1, gt=0, le=1000)
    # Setzt der Leser, wenn er es weiss; sonst entscheidet app/services/bon.py.
    art: str | None = Field(None, max_length=10)


class BonZuordnungIn(BaseModel):
    """Ein Kuerzel einem Produkt zuordnen: vorhandenes per ``product_id`` oder
    neues per ``name``. ``menge``/``einheit`` je Bonzeile mit Anzahl 1."""
    kuerzel: str = Field(..., min_length=1, max_length=120)
    product_id: int | None = None
    name: str | None = Field(None, max_length=200)
    bereich: str = Field("lebensmittel", max_length=20)
    menge: float | None = Field(None, gt=0, le=1_000_000)
    einheit: str | None = Field(None, max_length=20)

    _einheit_pruefen = field_validator("einheit", mode="before")(_pruefe_einheit_feld)


class BonIn(BaseModel):
    kette: str = Field(..., max_length=20)
    am: date
    # Bonsumme; stimmt sie nicht mit den Zeilen ueberein, bucht nichts.
    gesamt: float | None = Field(None, gt=0, le=1_000_000)
    zeilen: list[BonZeileIn] = Field(..., min_length=1, max_length=300)
    zuordnungen: list[BonZuordnungIn] = Field(default_factory=list, max_length=300)


class BonZeileOut(BaseModel):
    text: str
    kuerzel: str
    betrag: float
    anzahl: float
    art: str
    # ware: bekannt (gelernt) | zugeordnet (aus diesem Aufruf) | offen
    stand: str | None = None
    product_id: int | None = None
    product_name: str | None = None
    menge: float | None = None
    einheit: str | None = None
    vorschlaege: list[dict] = []


class BonOut(BaseModel):
    kette: str
    am: date
    gesamt: float | None
    zeilensumme: float
    summe_stimmt: bool
    zeilen: list[BonZeileOut]
    offen: list[str]
    nicht_ware: float
    # Nach dem Buchen, oder wenn derselbe Bon schon gebucht ist:
    einkauf_id: int | None = None
    schon_gebucht: bool = False
    posten: list[int] = []
