"""Bon bucht ein, Stufe 1: der Kern ohne Leser (seit 2026-12-25, Aufgabe a6d9cc5f).

Owner 2026-12-12 (einkaufsliste der Planung, Runde L): **der geteilte e-Bon ist
das Einbuchen.** Er bucht die Ware mit Preis, Laden und Datum auf den Shopfloor;
eingelagert wird danach wie nach jedem Einbuch-Lauf. Wer per Bon einbucht, bucht
dieselbe Ware nicht noch einmal von Hand.

Hier steht, was mit einem **gelesenen** Bon geschieht. Den Leser je Kette
(Kaufland, Lidl, Netto als PDF, exakt, keine Texterkennung) gibt es noch nicht:
er entsteht erst an einem echten e-Bon, sonst waere das Format geraten. Er
liefert dann Kette, Datum, Summe und Zeilen in der Form von ``BonIn``.

Regeln:

* **Nicht jede Zeile ist Ware.** Pfand, Leergut, Tueten und Rabatte (jeder
  negative Betrag) buchen nichts. Ein Rabatt wird **nicht** auf eine Ware
  verteilt (wie beim Gesamtbetrag im Lauf: nichts wird verteilt), er bleibt in
  der Bonsumme.
* **Ein Kuerzel wird einmal zugeordnet und dann gelernt**, je Kette
  (``BonKuerzel``). Es gibt keine Zuordnung aus Namensaehnlichkeit: die
  ``vorschlaege`` sind nur Vorschlaege, gebucht wird erst nach der Wahl.
* **Alles oder nichts.** Ein offenes Kuerzel, eine fehlende Menge oder eine
  Bonsumme, die nicht zu den Zeilen passt, lehnt den ganzen Bon ab. Die Summe
  ist die Probe, dass der Leser richtig gelesen hat.
* **Derselbe Bon bucht einmal.** Der Fingerabdruck (Kette, Datum, Summe,
  Zeilen) steht am Einkauf; ein zweites Teilen antwortet mit dem ersten Einkauf.
* Gleiche Kuerzel in einem Bon werden **ein** Posten (ein Posten je MHD, wie
  im Lauf). Das MHD kommt als Vorschlag aus der ueblichen Haltbarkeit, ab Bondatum.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bereiche import NACH_SCHLUESSEL, VORRAT, VORRAT_SCHLUESSEL
from app.domain import DomainError, normalise_amount
from app.ketten import KETTEN
from app.models import BonKuerzel, Einkauf, Product, StockEntry
from app.schemas import BON_ARTEN, BonIn, BonZuordnungIn

# Abweichung, ab der Bonsumme und Zeilen nicht mehr zusammenpassen (Rundung).
SUMMEN_TOLERANZ = 0.01

_PFAND = re.compile(r"pfand|leergut")
_TUETE = re.compile(r"tragetasche|tragetüte|tragetuete|papiertüte|papiertuete|\btüte\b|\btuete\b")
_RABATT = re.compile(r"rabatt|preisvorteil|coupon|gutschein|nachlass")


def kuerzel_aus(text: str) -> str:
    """Kuerzel als Schluessel: klein, Leerraum gefaltet."""
    return " ".join(text.casefold().split())


def art_der_zeile(text: str, betrag: float, art: str | None = None) -> str:
    if art is not None:
        if art not in BON_ARTEN:
            raise DomainError("Unbekannte Art einer Bonzeile", {"art": art, "erlaubt": list(BON_ARTEN)})
        return art
    t = kuerzel_aus(text)
    if betrag < 0 or _RABATT.search(t):
        return "rabatt"
    if _PFAND.search(t):
        return "pfand"
    if _TUETE.search(t):
        return "tuete"
    return "ware"


def fingerabdruck(body: BonIn) -> str:
    roh = json.dumps({
        "kette": body.kette, "am": body.am.isoformat(),
        "gesamt": None if body.gesamt is None else round(body.gesamt, 2),
        "zeilen": [[kuerzel_aus(z.text), round(z.betrag, 2), z.anzahl] for z in body.zeilen],
    }, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(roh.encode()).hexdigest()


class BonService:
    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    def pruefen(self, body: BonIn) -> dict:
        """Was der Bon buchen wuerde, ohne zu schreiben."""
        if body.kette not in KETTEN:
            raise DomainError("Unbekannte Ladenkette", {"kette": body.kette})
        gelernt = {
            k.kuerzel: k for k in self.db.execute(
                select(BonKuerzel).where(BonKuerzel.kette == body.kette)
            ).scalars()
        }
        zuordnungen = {kuerzel_aus(z.kuerzel): z for z in body.zuordnungen}
        zeilen: list[dict] = []
        offen: list[str] = []
        nicht_ware = 0.0
        for z in body.zeilen:
            kuerzel = kuerzel_aus(z.text)
            art = art_der_zeile(z.text, z.betrag, z.art)
            zeile = {"text": z.text, "kuerzel": kuerzel, "betrag": round(z.betrag, 2),
                     "anzahl": z.anzahl, "art": art, "vorschlaege": []}
            if art != "ware":
                nicht_ware += z.betrag
                zeilen.append(zeile)
                continue
            if kuerzel in zuordnungen:
                produkt, menge, einheit = self._aus_zuordnung(zuordnungen[kuerzel])
                zeile["stand"] = "zugeordnet"
            elif kuerzel in gelernt:
                k = gelernt[kuerzel]
                produkt, menge, einheit = k.product, k.menge, k.einheit
                zeile["stand"] = "bekannt"
            else:
                produkt, menge, einheit = None, None, None
                zeile["stand"] = "offen"
                zeile["vorschlaege"] = self._vorschlaege(kuerzel)
                if kuerzel not in offen:
                    offen.append(kuerzel)
            if produkt is not None:
                zeile.update(product_id=produkt.id, product_name=produkt.name)
                if menge is None:
                    zeile["stand"] = "offen"
                    if kuerzel not in offen:
                        offen.append(kuerzel)
                else:
                    zeile.update(menge=round(menge * z.anzahl, 3), einheit=einheit)
            zeilen.append(zeile)

        zeilensumme = round(sum(z.betrag for z in body.zeilen), 2)
        summe_stimmt = body.gesamt is None or abs(zeilensumme - body.gesamt) <= SUMMEN_TOLERANZ
        schon = self.db.execute(
            select(Einkauf).where(Einkauf.bon_fingerabdruck == fingerabdruck(body))
        ).scalar_one_or_none()
        return {
            "kette": body.kette, "am": body.am, "gesamt": body.gesamt,
            "zeilensumme": zeilensumme, "summe_stimmt": summe_stimmt,
            "zeilen": zeilen, "offen": offen, "nicht_ware": round(nicht_ware, 2),
            "einkauf_id": schon.id if schon else None, "schon_gebucht": schon is not None,
            "posten": [p.id for p in schon_posten(self.db, schon)] if schon else [],
        }

    # ------------------------------------------------------------------
    def buchen(self, body: BonIn) -> tuple[dict, list[StockEntry]]:
        """Bucht den Bon. Laeuft in der Schreibsperre des Aufrufers."""
        vorschau = self.pruefen(body)
        if vorschau["schon_gebucht"]:
            return vorschau, []
        if not vorschau["summe_stimmt"]:
            raise DomainError(
                f"Die Zeilen ergeben {vorschau['zeilensumme']:.2f} €, der Bon sagt "
                f"{body.gesamt:.2f} €. Der Bon ist nicht richtig gelesen, nichts gebucht.",
                {"zeilensumme": vorschau["zeilensumme"], "gesamt": body.gesamt},
            )
        if vorschau["offen"]:
            raise DomainError("Diese Kürzel brauchen erst ein Produkt (und eine Menge)",
                              {"offen": vorschau["offen"]})
        ware = [z for z in vorschau["zeilen"] if z["art"] == "ware"]
        if not ware:
            raise DomainError("Auf dem Bon steht keine Ware", {})

        for zuordnung in body.zuordnungen:
            self._lernen(body.kette, zuordnung)

        # Gleiches Kuerzel = ein Posten; Menge und Preis summiert.
        je_kuerzel: dict[str, dict] = {}
        for z in ware:
            menge, einheit = normalise_amount(z["menge"], z["einheit"])
            g = je_kuerzel.setdefault(z["kuerzel"], {
                "product_id": z["product_id"], "menge": 0.0, "einheit": einheit, "preis": 0.0})
            g["menge"] += menge
            g["preis"] += z["betrag"]

        bereiche = Counter()
        produkte = {p.id: p for p in self.db.execute(
            select(Product).where(Product.id.in_({g["product_id"] for g in je_kuerzel.values()}))
        ).scalars()}
        posten: list[StockEntry] = []
        for g in je_kuerzel.values():
            produkt = produkte[g["product_id"]]
            bereiche[produkt.bereich] += 1
            mhd = (body.am + timedelta(days=produkt.shelf_life_days_default)
                   if produkt.shelf_life_days_default else None)
            p = StockEntry(product_id=produkt.id, quantity=round(g["menge"], 3), unit=g["einheit"],
                           mhd=mhd, purchase_date=body.am, platz_id=None,
                           preis=round(g["preis"], 2), eingangsmenge=round(g["menge"], 3))
            self.db.add(p)
            posten.append(p)

        einkauf = Einkauf(bereich=bereiche.most_common(1)[0][0], am=body.am,
                          laden=KETTEN[body.kette], kette=body.kette,
                          gesamt=body.gesamt if body.gesamt is not None else vorschau["zeilensumme"],
                          bon_fingerabdruck=fingerabdruck(body))
        self.db.add(einkauf)
        self.db.flush()
        for p in posten:
            p.einkauf_id = einkauf.id
        self.db.flush()
        vorschau.update(einkauf_id=einkauf.id, posten=[p.id for p in posten])
        for z in vorschau["zeilen"]:
            if z.get("stand") == "zugeordnet":
                z["stand"] = "bekannt"
        return vorschau, posten

    # ------------------------------------------------------------------
    def _aus_zuordnung(self, z: BonZuordnungIn) -> tuple[Product | None, float | None, str | None]:
        produkt = None
        if z.product_id is not None:
            produkt = self.db.get(Product, z.product_id)
            if produkt is None:
                raise DomainError("Produkt nicht gefunden", {"product_id": z.product_id})
        elif (name := (z.name or "").strip()):
            from app.services.laeufe import LaufService
            produkt = LaufService(self.db)._produkt_per_name(name, z.bereich)
            if produkt is None:
                b = NACH_SCHLUESSEL.get(z.bereich)
                if b is None or b.bauart != VORRAT:
                    raise DomainError("Ein Bon bucht nur Vorräte", {"bereich": z.bereich})
                einheit = normalise_amount(1, z.einheit)[1] if z.einheit else "piece"
                produkt = Product(name=name, bereich=z.bereich, default_unit=einheit)
                self.db.add(produkt)
                self.db.flush()
        else:
            raise DomainError("Eine Zuordnung braucht ein Produkt oder einen Namen",
                              {"kuerzel": z.kuerzel})
        if produkt.bereich not in VORRAT_SCHLUESSEL:
            raise DomainError("Ein Bon bucht nur Vorräte", {"product_id": produkt.id})
        if z.menge is not None:
            menge, einheit = normalise_amount(z.menge, z.einheit or produkt.default_unit)
            return produkt, menge, einheit
        if produkt.typical_pack_sizes:
            return produkt, float(produkt.typical_pack_sizes[0]), produkt.default_unit
        if produkt.default_unit == "piece":
            return produkt, 1.0, "piece"
        # Wie im Lauf (`menge_fehlt`): keine erfundene Menge in Gramm.
        return produkt, None, None

    def _lernen(self, kette: str, z: BonZuordnungIn) -> None:
        produkt, menge, einheit = self._aus_zuordnung(z)
        if produkt is None or menge is None or einheit is None:
            raise DomainError("Für dieses Kürzel fehlt die Menge", {"kuerzel": z.kuerzel})
        kuerzel = kuerzel_aus(z.kuerzel)
        k = self.db.execute(
            select(BonKuerzel).where(BonKuerzel.kette == kette, BonKuerzel.kuerzel == kuerzel)
        ).scalar_one_or_none()
        if k is None:
            k = BonKuerzel(kette=kette, kuerzel=kuerzel)
            self.db.add(k)
        k.product_id, k.menge, k.einheit = produkt.id, menge, einheit
        k.geaendert_am = datetime.now(timezone.utc)
        self.db.flush()

    def _vorschlaege(self, kuerzel: str, anzahl: int = 5) -> list[dict]:
        woerter = {w for w in re.split(r"[^\wäöüß]+", kuerzel) if len(w) >= 3 and not w.isdigit()}
        if not woerter:
            return []
        treffer = []
        for p in self.db.execute(
            select(Product).where(Product.bereich.in_(VORRAT_SCHLUESSEL)).order_by(Product.name)
        ).scalars():
            name = p.name.casefold()
            gleich = sum(1 for w in woerter if w in name)
            if gleich:
                treffer.append((-gleich, p.name, {"product_id": p.id, "name": p.name}))
        treffer.sort(key=lambda t: (t[0], t[1]))
        return [t[2] for t in treffer[:anzahl]]


def schon_posten(db: Session, einkauf: Einkauf) -> list[StockEntry]:
    return list(db.execute(
        select(StockEntry).where(StockEntry.einkauf_id == einkauf.id).order_by(StockEntry.id)
    ).scalars())
