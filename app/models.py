"""ORM models: Product, StockEntry, ConsumptionEvent, Platz, Sache, Verlauf, Einkauf, Schritt, Strichcode."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import settings
from app.db import Base

_OWNER = settings.DEFAULT_OWNER_SUB


# ---------------------------------------------------------------------------
# JSON helpers (same pattern as MealPrep)
# ---------------------------------------------------------------------------

def _json_default(val: Any) -> str | None:
    if val is None:
        return None
    return json.dumps(val, ensure_ascii=False)


def _json_load(raw: str | None) -> Any:
    if raw is None:
        return None
    return json.loads(raw)


# ---------------------------------------------------------------------------
# Product – Stammdaten
# ---------------------------------------------------------------------------

class Product(Base):
    __tablename__ = "product"
    # Eindeutigkeit pro Tenant statt global (sonst blockiert Tenant A den Namen/Barcode fuer B).
    __table_args__ = (
        UniqueConstraint("owner_sub", "name", name="uq_product_owner_name"),
        UniqueConstraint("owner_sub", "barcode", name="uq_product_owner_barcode"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    barcode: Mapped[str | None] = mapped_column(String(50), nullable=True)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Bereich aus app/bereiche.py (nur Bauart „vorrat"). Altbestand = Lebensmittel.
    bereich: Mapped[str] = mapped_column(
        String(20), nullable=False, default="lebensmittel", server_default="lebensmittel",
        index=True,
    )
    default_unit: Mapped[str] = mapped_column(String(20), default="g")
    nutrition_per_100_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    typical_pack_sizes_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    shelf_life_type: Mapped[str] = mapped_column(String(10), default="MHD")
    shelf_life_days_default: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Eigenes Foto je Produkt (0022), Dateiname in der Foto-Ablage (`app/services/fotos.py`).
    foto: Mapped[str | None] = mapped_column(String(80), nullable=True)
    synonyms_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    min_stock: Mapped[float | None] = mapped_column(Float, nullable=True)
    min_stock_unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Hoechstbestand: die Einkaufsliste fuellt bis hierhin auf (Einheit wie
    # min_stock_unit). Leer = bis zum Mindestbestand.
    max_stock: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    stock_entries: Mapped[list[StockEntry]] = relationship(
        "StockEntry", back_populates="product", cascade="all, delete-orphan"
    )

    # --- JSON properties ---

    @property
    def nutrition_per_100(self) -> dict | None:
        return _json_load(self.nutrition_per_100_json)

    @nutrition_per_100.setter
    def nutrition_per_100(self, val: dict | None) -> None:
        self.nutrition_per_100_json = _json_default(val)

    @property
    def typical_pack_sizes(self) -> list[int]:
        return _json_load(self.typical_pack_sizes_json) or []

    @typical_pack_sizes.setter
    def typical_pack_sizes(self, val: list[int]) -> None:
        self.typical_pack_sizes_json = _json_default(val)

    @property
    def synonyms(self) -> list[str]:
        return _json_load(self.synonyms_json) or []

    @synonyms.setter
    def synonyms(self, val: list[str]) -> None:
        self.synonyms_json = _json_default(val)


# ---------------------------------------------------------------------------
# StockEntry – Lagerbestand
# ---------------------------------------------------------------------------

class StockEntry(Base):
    __tablename__ = "stock_entry"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("product.id"), nullable=False
    )
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), default="g")
    mhd: Mapped[date | None] = mapped_column(Date, nullable=True)
    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Lagerplatz; leer = Shopfloor, noch nicht eingelagert (der Planung: Vorrat
    # kennt nur Platz oder Shopfloor, Verliehen und Vermisst gibt es nur fuer Sachen).
    platz_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("platz.id"), nullable=True, index=True
    )
    lot_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    preis: Mapped[float | None] = mapped_column(Float, nullable=True)
    eingangsmenge: Mapped[float | None] = mapped_column(Float, nullable=True)
    einkauf_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("einkauf.id"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )
    opened_at: Mapped[date | None] = mapped_column(Date, nullable=True)

    product: Mapped[Product] = relationship("Product", back_populates="stock_entries")
    platz: Mapped[Platz | None] = relationship("Platz")
    consumption_events: Mapped[list[ConsumptionEvent]] = relationship(
        "ConsumptionEvent", back_populates="stock_entry"
    )


# ---------------------------------------------------------------------------
# ConsumptionEvent – Verbrauchsbuchung
# ---------------------------------------------------------------------------

class ConsumptionEvent(Base):
    __tablename__ = "consumption_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    stock_entry_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stock_entry.id"), nullable=False
    )
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    consumed_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )
    reason: Mapped[str] = mapped_column(String(20), default="verbraucht")
    source: Mapped[str] = mapped_column(String(20), default="manual")
    ref_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    stock_entry: Mapped[StockEntry] = relationship(
        "StockEntry", back_populates="consumption_events"
    )


# ---------------------------------------------------------------------------
# Platz – Raum › Regal › Fach › Kiste, mit Etikett
# ---------------------------------------------------------------------------

class Platz(Base):
    """Ein Lagerplatz. Die Verschachtelung ist fest (`app/services/plaetze.py`).

    `kennung` (`L-001`) steht auf dem Etikett und wird nie neu vergeben,
    auch nicht nach dem Loeschen: ein Etikett klebt, und ein altes Etikett,
    das auf einen neuen Platz zeigt, raeumt Dinge ins falsche Fach.
    """

    __tablename__ = "platz"
    __table_args__ = (UniqueConstraint("owner_sub", "kennung", name="uq_platz_owner_kennung"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    kennung: Mapped[str] = mapped_column(String(12), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    art: Mapped[str] = mapped_column(String(10), nullable=False)
    eltern_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("platz.id"), nullable=True, index=True
    )
    # Nur Kisten: was drin ist (Kleidung und Saison fuehren keine Einzelstuecke)
    # und optional der Bereich, zu dem die Kiste gehoert.
    inhalt: Mapped[str | None] = mapped_column(Text, nullable=True)
    bereich: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    gilt_angebrochen: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    # Hier (auch in Plaetzen darunter) wird lueckenlos gefuehrt: jede Packung
    # eine Zeile, Auslagern nach FEFO (app/planbar.py, VORRAT_KONZEPT.md). Keller.
    streng: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )

    eltern: Mapped[Platz | None] = relationship("Platz", remote_side="Platz.id")


# ---------------------------------------------------------------------------
# Sache – alles, was kein Vorrat ist (Technik-Stuecke, spaeter Werkstatt)
# ---------------------------------------------------------------------------

VERBLEIB = ("eingelagert", "shopfloor", "vermisst", "verliehen")
ABGAENGE = {"verkauft": "Verkauft", "weg": "Weg"}
ZUSTAENDE = ("Neu", "Sehr gut", "Gut", "Gebraucht", "Beschädigt", "Ungeprüft")
SHOPFLOOR_GRUENDE = {
    "im_einsatz": "Im Einsatz",
    "reparatur": "In Reparatur",
    "verkauf_vorbereiten": "Verkauf vorbereiten",
    "rippen": "Rippen",
    "schauen": "Schauen",
}


class Sache(Base):
    """Eine Sache: ein Ding, eine Zeile (bis 2026-11-01 `electronic_asset`).

    Lagerplatz und Verbleib sind zwei Dinge (Vorbild medien): `platz_id`
    sagt, wohin die Sache gehoert, und bleibt beim Herausholen stehen;
    `verbleib` sagt, wo sie ist. Auf dem Shopfloor heisst ein leerer Grund
    „noch nicht eingelagert"; „Im Einsatz" ist der Verkaufsschutz.
    """

    __tablename__ = "sache"
    # Der Strichcode ist NICHT eindeutig (seit 0009): er nennt die Sorte,
    # nicht das Stueck. Das Stueck ist die Kennung `S-0001` auf dem Etikett;
    # die Seriennummer bleibt eindeutig, weil sie genau ein Geraet meint.
    __table_args__ = (
        UniqueConstraint("owner_sub", "serial", name="uq_sache_owner_serial"),
        UniqueConstraint("owner_sub", "kennung", name="uq_sache_owner_kennung"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    bereich: Mapped[str] = mapped_column(
        String(20), nullable=False, default="technik", server_default="technik", index=True
    )
    # Fortlaufend je Mandant, nie neu vergeben (`app/services/sachen.py`).
    kennung: Mapped[str] = mapped_column(String(12), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    brand: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model: Mapped[str | None] = mapped_column(String(150), nullable=True)
    serial: Mapped[str | None] = mapped_column(String(150), nullable=True)
    barcode: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    # Nur Filme & Medien (Bauart `exemplar`, Stufe 5): der Titel lebt im
    # medien-Katalog, hier stehen seine Nummer und was das Stueck selbst ist.
    # `name` traegt eine Kopie des Katalogtitels zur Anzeige.
    titel_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    teil: Mapped[str | None] = mapped_column(String(80), nullable=True)
    edition: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Nur Buecher: Hardcover, Taschenbuch … (seit 0013, `EINBAENDE` als Vorschlag).
    einband: Mapped[str | None] = mapped_column(String(30), nullable=True)
    medium: Mapped[str | None] = mapped_column(String(30), nullable=True)
    medientyp: Mapped[str | None] = mapped_column(String(30), nullable=True)
    titel_huelle: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Dateiname in der Foto-Ablage (`app/services/fotos.py`), kein Pfad.
    foto: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Weitere Bildplaetze (seit 0014): {"hinten": "sache-11-….jpg", …}. Der Platz
    # „vorne“ ist immer `foto`, damit Vorschau, medien und alte Apps gleich bleiben.
    bilder_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Nur Filme & Medien: wie viele Discs zum Stueck gehoeren und welche fehlen.
    discs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    discs_fehlen_json: Mapped[str | None] = mapped_column(String(80), nullable=True)
    einkauf_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("einkauf.id"), nullable=True, index=True
    )

    condition: Mapped[str] = mapped_column(String(30), default="Gut", index=True)
    status: Mapped[str] = mapped_column(String(30), default="aktiv", index=True)
    platz_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("platz.id"), nullable=True, index=True
    )
    verbleib: Mapped[str] = mapped_column(
        String(20), nullable=False, default="shopfloor", server_default="shopfloor", index=True
    )
    shopfloor_grund: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Stufe 7b: an wen verliehen, nur die Kennung des Kontakts aus Saganta
    # Kontakte (seit 0025). Nie ein Name: Kontakte sind im Tresor nur im
    # Geraet lesbar, der Name kommt in der Oberflaeche von kontakte.home.arpa.
    # Gesetzt genau dann, wenn `verbleib == "verliehen"`.
    verliehen_an: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Abgegangen (Stufe 7a): `abgang` gesetzt heisst „nicht mehr im Haus".
    # Jede Liste filtert mit `Sache.im_bestand()`; `verbleib` und `platz_id`
    # bleiben stehen, damit ein Zuruecknehmen den Stand vorher wiederfindet.
    abgang: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    abgang_am: Mapped[date | None] = mapped_column(Date, nullable=True)
    erloes: Mapped[float | None] = mapped_column(Float, nullable=True)
    abgang_plattform: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Stand in der Verkaufsstelle Marktdienst (offen, inseriert, reserviert, verkauft),
    # leer = nicht dort. Gesetzt nur von `app/services/verkaufsstelle.py`.
    marktdienst: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)

    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    purchase_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    purchase_source: Mapped[str | None] = mapped_column(String(100), nullable=True)
    purchase_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    warranty_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    estimated_resale_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    resale_confidence: Mapped[str | None] = mapped_column(String(30), nullable=True)
    sell_decision: Mapped[str] = mapped_column(String(30), default="behalten", index=True)
    sell_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    desired_min_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    manual_pin: Mapped[int] = mapped_column(Integer, default=0, index=True)

    # Live-Marktwert (marktdienst-Median), getrennt vom manuellen estimated_resale_value.
    market_value_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    market_value_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    ebay_item_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    ebay_watch_query: Mapped[str | None] = mapped_column(String(250), nullable=True)
    external_refs_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    platz: Mapped[Platz | None] = relationship("Platz")

    @property
    def external_refs(self) -> dict:
        return _json_load(self.external_refs_json) or {}

    @external_refs.setter
    def external_refs(self, val: dict | None) -> None:
        self.external_refs_json = _json_default(val or {})

    @property
    def bilder(self) -> dict[str, str]:
        """Platz -> Dateiname, mit „vorne“ aus `foto`."""
        weitere = _json_load(self.bilder_json) or {}
        alle = {"vorne": self.foto} if self.foto else {}
        alle.update({k: v for k, v in weitere.items() if k != "vorne" and v})
        return alle

    def bild_setzen(self, platz: str, name: str | None) -> None:
        if platz == "vorne":
            self.foto = name
            return
        weitere = {k: v for k, v in (_json_load(self.bilder_json) or {}).items() if v}
        if name:
            weitere[platz] = name
        else:
            weitere.pop(platz, None)
        self.bilder_json = _json_default(weitere) if weitere else None

    @property
    def discs_fehlen(self) -> list[int]:
        return list(_json_load(self.discs_fehlen_json) or [])

    @discs_fehlen.setter
    def discs_fehlen(self, val: list[int] | None) -> None:
        self.discs_fehlen_json = _json_default(sorted(set(val))) if val else None

    @property
    def vollstaendigkeit(self) -> str | None:
        """„2 Discs“ oder „2 Discs, Disc 2 fehlt“ (Anzeige und Spiegel an medien)."""
        if not self.discs:
            return None
        text = "1 Disc" if self.discs == 1 else f"{self.discs} Discs"
        fehlen = self.discs_fehlen
        if fehlen:
            nummern = ", ".join(str(n) for n in fehlen)
            text += f", Disc {nummern} fehl{'t' if len(fehlen) == 1 else 'en'}"
        return text

    @property
    def estimated_profit(self) -> float | None:
        if self.estimated_resale_value is None or self.purchase_price is None:
            return None
        return round(self.estimated_resale_value - self.purchase_price, 2)

    @classmethod
    def im_bestand(cls):
        """Filter fuer jede Liste: nur, was nicht abgegangen ist."""
        return cls.abgang.is_(None)

    @property
    def in_active_use(self) -> bool:
        return self.verbleib == "shopfloor" and self.shopfloor_grund == "im_einsatz"

    @property
    def usage_status(self) -> str:
        return "daily_use" if self.in_active_use else "reserve"

    @property
    def effective_market_value(self) -> float | None:
        # Marktwert (live) gewinnt, manueller Schätzwert ist Fallback.
        if self.market_value_eur is not None:
            return self.market_value_eur
        return self.estimated_resale_value


# ---------------------------------------------------------------------------
# Verlauf – jede Aenderung Feld fuer Feld
# ---------------------------------------------------------------------------

class Verlauf(Base):
    """Was sich wann geaendert hat, je Feld (Vorbild medien).

    Daraus kommen spaeter Alterung („seit 40 Tagen verliehen") und die
    Mahnliste, nicht aus einem Datumsfeld an der Sache. Ein geloeschter Platz
    hinterlaesst hier seine Kennung (`feld="geloescht"`), damit sie nie neu
    vergeben wird.
    """

    __tablename__ = "verlauf"
    __table_args__ = (Index("ix_verlauf_ziel", "ziel", "ziel_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    # "sache", "posten", "platz" oder "produkt"; bewusst kein Fremdschluessel, der Verlauf
    # ueberlebt das, worueber er berichtet.
    ziel: Mapped[str] = mapped_column(String(10), nullable=False)
    ziel_id: Mapped[int] = mapped_column(Integer, nullable=False)
    feld: Mapped[str] = mapped_column(String(30), nullable=False)
    alt: Mapped[str | None] = mapped_column(Text, nullable=True)
    neu: Mapped[str | None] = mapped_column(Text, nullable=True)
    am: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now(),
        index=True,
    )


# ---------------------------------------------------------------------------
# Einkauf – ein Einbuch-Lauf mit Gesamtbetrag und Laden
# ---------------------------------------------------------------------------

class Einkauf(Base):
    """Was ein Einbuch-Lauf gekostet hat (Stufe 4, Owner 2026-11-01).

    Bei Vorraeten wird der Gesamtbetrag **nicht** verteilt: 1 kg Mehl und
    200 g Kaese nach Menge gewichtet ergaeben ausgedachte Einzelpreise. Er
    beantwortet „was kostete der Einkauf", die Einzelpreise am Posten den Rest.
    Bei Sachen verteilt der Lauf den Betrag auf die Stuecke ohne eigenen Preis
    (`app/services/laeufe.py`).
    """

    __tablename__ = "einkauf"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    bereich: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    am: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    laden: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Eine der Ketten aus app/ketten.py, leer = Sonstiger (Preisvergleich Stufe 1).
    kette: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    gesamt: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Nur bei einem Einkauf aus einem geteilten Bon (seit 0024): derselbe Bon
    # zweimal geteilt bucht nicht zweimal (`app/services/bon.py`).
    bon_fingerabdruck: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )

    __table_args__ = (
        Index("uq_einkauf_owner_bon", "owner_sub", "bon_fingerabdruck", unique=True),
    )


class BonKuerzel(Base):
    """Bon-Kuerzel einer Kette -> Produkt, einmal zugeordnet, dann gelernt (seit 0024).

    Owner 2026-12-12 (einkaufsliste der Planung, „Bon nur fuer Preise“): ein
    Kuerzel wie „H-MILCH 3,5% 1L“ wird einmal einem Produkt zugeordnet; der
    naechste Bon derselben Kette findet es von selbst. Je Kette, weil dasselbe
    Kuerzel bei zwei Ketten Verschiedenes meinen kann. ``menge``/``einheit`` ist
    die Menge **einer** Bonzeile mit Anzahl 1 (eine Packung).

    ``ondelete=CASCADE``: faellt das Produkt, faellt die Zuordnung mit, sonst
    scheiterte jedes Produkt-Loeschen am Fremdschluessel. Holt der Papierkorb
    das Produkt zurueck, ist das Kuerzel beim naechsten Bon einmal neu zuzuordnen.
    """

    __tablename__ = "bon_kuerzel"
    __table_args__ = (
        UniqueConstraint("owner_sub", "kette", "kuerzel", name="uq_bon_kuerzel_owner_kette"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    kette: Mapped[str] = mapped_column(String(20), nullable=False)
    kuerzel: Mapped[str] = mapped_column(String(120), nullable=False)
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("product.id", ondelete="CASCADE"), nullable=False, index=True
    )
    menge: Mapped[float] = mapped_column(Float, nullable=False)
    einheit: Mapped[str] = mapped_column(String(20), nullable=False)
    geaendert_am: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )

    product: Mapped["Product"] = relationship()



class Inventur(Base):
    """Eine Zaehlung an einem Platz (Stufe 8, 2026-11-14).

    Die Inventur bucht nichts von selbst (Owner-Runde 2026-11-01): sie
    vergleicht Gesehenes mit Erwartetem und legt jede Abweichung als Vorschlag
    auf die Bestaetigungsliste. Erst ``uebernehmen`` je Abweichung aendert
    Verbleib, Platz oder Menge. Die Abweichungen liegen als JSON-Liste in
    ``abweichungen_json`` (``app/services/inventur.py`` kennt die Form); eine
    Inventur ist erledigt, wenn jede Abweichung entschieden ist.
    """

    __tablename__ = "inventur"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    platz_id: Mapped[int] = mapped_column(Integer, ForeignKey("platz.id"), nullable=False, index=True)
    zustand: Mapped[str] = mapped_column(String(12), nullable=False, default="offen", index=True)
    gesehen_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    abweichungen_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    begonnen_am: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )
    erledigt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    platz: Mapped[Platz] = relationship("Platz")


class Schritt(Base):
    """Eine Buchung, die die Lager-App im Keller ohne Netz gemerkt hat.

    Owner 2026-11-11: einbuchen und lagern im Keller, oben gesendet. Die App gibt
    jedem Schritt eine eigene Kennung (`schluessel`); der Dienst bucht ihn genau
    einmal und gibt beim zweiten Senden die gespeicherte Antwort zurueck.

    Darum geht es: die Verbindung reisst genau zwischen Commit und Antwort.
    Ohne diese Zeile buchte das zweite Senden eine Packung Nudeln doppelt.

    `status`: erledigt · klaeren (Rueckfrage offen) · fehler (abgelehnt, mit
    `meldung`) · verworfen · wartet (Abschluss, dessen Scans noch offen sind) ·
    laeuft (nur waehrend der Buchung; bleibt es stehen, ist der Dienst dabei
    gestorben und niemand weiss, ob gebucht wurde).
    """

    __tablename__ = "schritt"
    __table_args__ = (
        UniqueConstraint("owner_sub", "schluessel", name="uq_schritt_owner_schluessel"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    schluessel: Mapped[str] = mapped_column(String(64), nullable=False)
    # einbuchen | lagern | abschluss
    art: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    anfrage_json: Mapped[str] = mapped_column(Text, nullable=False)
    antwort_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    meldung: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Wann im Keller gescannt (Uhr des Telefons); fuer die Reihenfolge in „Klaeren“.
    gescannt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )
    geaendert_am: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )

    @property
    def anfrage(self) -> dict[str, Any]:
        return json.loads(self.anfrage_json)

    @property
    def antwort(self) -> dict[str, Any] | None:
        return json.loads(self.antwort_json) if self.antwort_json else None



class Strichcode(Base):
    """Strichcode -> Werk (`tt`), fuer die Erkennung im Einbuch-Lauf und im Keller.

    Owner 2026-11-11: „eigene Tabelle Strichcode -> tt, aus medien, jeder Buchung
    und gespeicherten UPCitemdb-Antworten“. Die App holt die Zeilen mit `tt` aufs
    Telefon (`/api/offline/strichcodes`) und erkennt damit ohne Netz.

    Eine UPCitemdb-Antwort ohne Werk bleibt mit `tt` leer stehen: so wird kein
    Strichcode zweimal nach draussen gefragt (Regel „keine Sammelabfrage“).
    """

    __tablename__ = "strichcode"
    __table_args__ = (UniqueConstraint("owner_sub", "code", name="uq_strichcode_owner_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    tt: Mapped[str | None] = mapped_column(String(20), nullable=True)
    titel: Mapped[str | None] = mapped_column(String(200), nullable=True)
    jahr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # medien | buchung | upcitemdb
    quelle: Mapped[str] = mapped_column(String(12), nullable=False)
    # Was UPCitemdb roh nannte (seit 0018): daraus Staffel, Edition und Discs.
    haendlertitel: Mapped[str | None] = mapped_column(String(300), nullable=True)
    geaendert_am: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )


class Papierkorb(Base):
    """Geloeschte Produkte, Posten, Sachen und Plaetze, 30 Tage (seit 2026-11-21).

    Entscheid 2026-11-06: Loeschen heisst in allen Saganta-Apps
    „Rueckgaengig-Leiste plus 30 Tage Papierkorb". Die Zeile wird wie bisher
    geloescht und hier als JSON abgelegt (Mechanik in `app/papierkorb_mechanik.py`,
    abgeglichene Kopie aus saganta), zurueck kommt sie mit derselben Nummer;
    neu Angelegtes ueberspringt Nummern im Korb (`_nummer_nicht_wiedervergeben` unten). Fotos bleiben auf der Platte,
    bis der Eintrag faellt (`daten.fotos`), sonst kaeme die Sache ohne Bild zurueck.
    """

    __tablename__ = "papierkorb"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_sub: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, server_default=_OWNER
    )
    # "produkt", "posten", "sache" oder "platz"
    art: Mapped[str] = mapped_column(String(10), nullable=False)
    alte_id: Mapped[str] = mapped_column(String(64), nullable=False)
    titel: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    daten: Mapped[str] = mapped_column(Text, nullable=False)
    geloescht_am: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


from sqlalchemy import event, text  # noqa: E402
from sqlalchemy.orm import Session, object_session  # noqa: E402

_KORB_ART = {Product: "produkt", StockEntry: "posten", Sache: "sache", Platz: "platz"}


def _hoechste_im_korb(connection, modell) -> int:
    if modell is ConsumptionEvent:
        sql = ("SELECT MAX(CAST(json_extract(v.value, '$.id') AS INTEGER)) "
               "FROM papierkorb, json_each(papierkorb.daten, '$.verbrauch') AS v "
               "WHERE papierkorb.art = 'posten'")
        return connection.execute(text(sql)).scalar() or 0
    return connection.execute(
        text("SELECT MAX(CAST(alte_id AS INTEGER)) FROM papierkorb WHERE art = :art"),
        {"art": _KORB_ART[modell]},
    ).scalar() or 0


_MERKER = "_nummern_im_flush"


def _nummer_nicht_wiedervergeben(mapper, connection, ziel) -> None:
    if ziel.id is not None or connection.dialect.name != "sqlite":
        return
    sitzung = object_session(ziel)
    merker = sitzung.info.setdefault(_MERKER, {}) if sitzung is not None else {}
    tabelle = mapper.local_table
    zuletzt = merker.get(tabelle.name, 0)
    korb = _hoechste_im_korb(connection, mapper.class_)
    if not korb and not zuletzt:
        return
    hoch = connection.execute(text(f"SELECT MAX(id) FROM {tabelle.name}")).scalar() or 0
    if korb > hoch or zuletzt:
        ziel.id = max(korb, hoch, zuletzt) + 1
        merker[tabelle.name] = ziel.id


def _merker_leeren(sitzung, *_args) -> None:
    sitzung.info.pop(_MERKER, None)


for _modell in (*_KORB_ART, ConsumptionEvent):
    event.listen(_modell, "before_insert", _nummer_nicht_wiedervergeben)
event.listen(Session, "after_flush", _merker_leeren)
event.listen(Session, "after_soft_rollback", _merker_leeren)
