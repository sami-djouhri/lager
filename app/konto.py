"""Der Loeschweg dieses Dienstes: welche Tabelle in welcher Reihenfolge faellt.

Die Mechanik liegt in ``konto_mechanik.py`` (dort auch, warum es hier keine
Netzroute gibt und wie die vier Kopien abgeglichen werden). Hier steht nur, was
dieser Dienst ueber seine eigenen Tabellen weiss.

    docker exec -w /app lager python -m app.konto --sub X [--loeschen]

DIE REIHENFOLGE IST NICHT FREI
================================

Alle Fremdschluessel dieses Dienstes tragen **kein** ``ondelete``, und
``PRAGMA foreign_keys=ON`` steht in ``db.py``. Ein Loeschen in falscher
Reihenfolge scheitert deshalb an der Datenbank, also mit einer Fehlermeldung
statt mit einer Aussage. Kinder zuerst:

    consumption_event -> stock_entry -> product
    stock_entry, sache -> platz  (platz haengt an sich selbst, faellt in einem Zug)
    stock_entry, sache -> einkauf
    bon_kuerzel       -> product  (ondelete=CASCADE, faellt trotzdem ausdruecklich vorher)
    verlauf           (haengt an nichts, bewusst ohne Fremdschluessel)
    schritt           (haengt an nichts, nennt Posten und Sachen nur im JSON)

Das Mandanten-Scoping aus ``app/tenant.py`` greift hier **nicht**: es haengt
an ``do_orm_execute`` und prueft ``is_select``. Ein rohes ``DELETE`` laeuft
daran vorbei, deshalb steht die Mandantenbedingung in jedem Schritt ausdruecklich.
Das ist Absicht und keine Umgehung: ein Loeschweg, der sich auf einen
Select-Filter verlaesst, haette keinen.
"""

from __future__ import annotations

from app import konto_mechanik as mechanik

PLAN = mechanik.Plan(
    dienst="lager",
    schritte=(
        mechanik.eigene("papierkorb", warum="Geloeschtes der letzten 30 Tage (Fotos zaehlt foto_dateien mit)"),
        mechanik.eigene("consumption_event", warum="Verbrauchsereignisse"),
        mechanik.eigene("stock_entry", warum="Bestandsposten"),
        mechanik.eigene("sache", warum="Sachen: Technik-Stuecke, spaeter Werkstatt"),
        mechanik.eigene("bon_kuerzel", warum="Gelernte Bon-Kuerzel je Kette (haengt am Produkt)"),
        mechanik.eigene("product", warum="Produktstammdaten des Mandanten"),
        mechanik.eigene("platz", warum="Lagerplaetze und Kisten"),
        mechanik.eigene("einkauf", warum="Einkaeufe aus dem Einbuch-Lauf"),
        mechanik.eigene("verlauf", warum="Aenderungsverlauf je Feld"),
        mechanik.eigene("schritt", warum="Postausgang der Lager-App: gesendete Buchungen und Rueckfragen"),
        mechanik.eigene("strichcode", warum="Strichcode -> Werk, gelernt aus Buchungen, medien und UPCitemdb"),
        mechanik.eigene("inventur", warum="Zaehlungen je Platz mit ihren Abweichungen (Stufe 8)"),
    ),
)

def foto_dateien(db, sub: str) -> list:
    """Die Fotos der Sachen und Produkte dieses Mandanten.

    Gesammelt VOR den Loeschschritten und erst nach dem Commit vollzogen
    (`konto_mechanik.ausfuehren`): danach nennt keine Zeile mehr einen Namen,
    und ein Foto ohne Zeile waere ein Bild aus einem geloeschten Konto, das
    niemand mehr findet.
    """
    from sqlalchemy import text

    from app.services import fotos

    import json

    namen: list[str] = []
    for foto, weitere in db.execute(
        text("SELECT foto, bilder_json FROM sache WHERE owner_sub = :s "
             "AND (foto IS NOT NULL OR bilder_json IS NOT NULL)"), {"s": sub}
    ).all():
        # Die weiteren Bildplaetze (seit 0014) gehoeren genauso zum Konto.
        namen += [foto] if foto else []
        namen += [n for n in (json.loads(weitere) if weitere else {}).values() if n]
    # Das eine Foto je Produkt (seit 0022).
    namen += [f for (f,) in db.execute(
        text("SELECT foto FROM product WHERE owner_sub = :s AND foto IS NOT NULL"), {"s": sub}
    ).all()]
    for (daten,) in db.execute(
        text("SELECT daten FROM papierkorb WHERE owner_sub = :s"), {"s": sub}
    ).all():
        namen += [n for n in (json.loads(daten or "{}").get("fotos") or []) if n]
    return [p for p in (fotos.pfad_fuer(n) for n in namen) if p is not None]


# Gegenprobe gegen die zweite Liste, die es in diesem Dienst schon gibt:
# ``app/tenant.py`` fuehrt ``TENANT_MODELS`` fuer das Select-Scoping. Beide
# Listen beschreiben dasselbe ("was gehoert einem Mandanten"), und wenn sie
# auseinanderlaufen, ist entweder das Scoping undicht oder der Loeschweg
# unvollstaendig. Geprueft wird in ``tests/test_konto_loeschplan.py``.


if __name__ == "__main__":
    from app import models  # noqa: F401  (fuellt Base.metadata, sonst laufen die Pruefungen blind)
    from app.db import Base, SessionLocal

    raise SystemExit(mechanik.als_programm(PLAN, Base.metadata, SessionLocal,
                                          dateien=foto_dateien))
