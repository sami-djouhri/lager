#!/usr/bin/env python3
"""Ablaufende Garantien auf den Event-Bus legen (brain-bus -> ntfy host-warn).

Bis 2026-11-14 meldete Wall-E (marktwatch) das fuer seine Assets. Die Assets sind
abgebaut, Sachen fuehrt das Lager (Entscheid 2026-11-14: der Garantie-Alarm
zieht ins Lager). Vorbild ist `finanzen/werkzeug/warnungen-melden.py`.

Gemeldet wird jede nicht abgegangene Sache im Bereich Technik, deren Garantie in
hoechstens FENSTER_TAGE Tagen endet. Gegen Wiederholung hilft der Cooldown in
brain-bus je Kennung (`lager-garantie-laeuft-ab`), nicht ein Zustand hier.

Rueckgabewert: 0 gemeldet oder nichts faellig, 1 eine Meldung ging nicht raus,
2 Dienst oder Broker nicht nutzbar. Kein Ersatzverhalten: wer bei totem Dienst
"nichts faellig" meldete, gaebe Entwarnung ohne Messung.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date

DIENST = os.environ.get("LAGER_URL", "http://127.0.0.1:8095")
FENSTER_TAGE = int(os.environ.get("GARANTIE_FENSTER_TAGE", "14"))
TOPIC = "homelab/lager/garantie/laeuft-ab"

MQTT_WIRT = os.environ.get("MQTT_HOST", "127.0.0.1")
MQTT_PORT = os.environ.get("MQTT_PORT", "1883")
MQTT_NUTZER = os.environ.get("MQTT_USER", "")


def melde(*teile) -> None:
    print(f"[garantie-melden {time.strftime('%Y-%m-%dT%H:%M:%S%z')}]", *teile, flush=True)


def _passwort() -> str:
    pfad = os.environ.get("MQTT_PASSWORD_FILE", "")
    if pfad:
        try:
            return pathlib.Path(pfad).read_text(encoding="utf-8").strip()
        except OSError as fehler:
            melde(f"FEHLER: MQTT_PASSWORD_FILE {pfad!r} nicht lesbar: {fehler}")
            return ""
    return os.environ.get("MQTT_PASSWORD", "")


def faellige(sachen: list[dict], heute: date, fenster: int = FENSTER_TAGE) -> list[dict]:
    """Sachen mit Garantieende in [heute, heute + fenster], frueheste zuerst.

    Abgegangene Sachen zaehlen nicht (verkauft oder entsorgt braucht keine
    Garantie mehr), eine bereits abgelaufene Garantie auch nicht: die Meldung
    soll vorher kommen, nachher ist sie Rauschen.
    """
    treffer = []
    for s in sachen:
        if s.get("abgang"):
            continue
        ende_roh = s.get("warranty_end")
        if not ende_roh:
            continue
        try:
            ende = date.fromisoformat(str(ende_roh)[:10])
        except ValueError:
            continue
        tage = (ende - heute).days
        if 0 <= tage <= fenster:
            treffer.append({"kennung": s.get("kennung") or "", "name": s.get("name") or "",
                            "ende": ende.isoformat(), "tage": tage})
    treffer.sort(key=lambda t: t["tage"])
    return treffer


def text(t: dict) -> str:
    wann = "heute" if t["tage"] == 0 else ("morgen" if t["tage"] == 1 else f"in {t['tage']} Tagen")
    kennung = f" ({t['kennung']})" if t["kennung"] else ""
    return f"Garantie von {t['name']}{kennung} endet {wann}, am {t['ende']}."


def hole_sachen() -> list[dict] | None:
    url = f"{DIENST}/api/electronics?bereich=technik&limit=500"
    try:
        with urllib.request.urlopen(url, timeout=30) as antwort:
            daten = json.loads(antwort.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as fehler:
        melde(f"FEHLER: lager antwortet HTTP {fehler.code}")
        return None
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as fehler:
        melde("FEHLER: lager nicht erreichbar:", fehler)
        return None
    if daten.get("total", 0) > len(daten.get("items", [])):
        # Eine abgeschnittene Liste saehe wie eine vollstaendige aus.
        melde(f"FEHLER: nur {len(daten['items'])} von {daten['total']} Sachen gelesen")
        return None
    return daten.get("items", [])


def sende(nachricht: dict) -> bool:
    """Wie im finanzen-Melder: rc=0 von mosquitto_pub beweist keine Zustellung
    (ACL-Abweisungen verwirft der Broker still), deshalb fest der Nutzer `homelab`
    in der Unit."""
    befehl = ["mosquitto_pub", "-h", MQTT_WIRT, "-p", MQTT_PORT,
              "-t", TOPIC, "-m", json.dumps(nachricht, ensure_ascii=False)]
    if MQTT_NUTZER:
        befehl += ["-u", MQTT_NUTZER, "-P", _passwort()]
    try:
        ergebnis = subprocess.run(befehl, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as fehler:
        melde("FEHLER beim Senden:", fehler)
        return False
    if ergebnis.returncode != 0:
        melde(f"FEHLER beim Senden: {ergebnis.stderr.strip()}")
        return False
    return True


def main() -> int:
    if MQTT_NUTZER and not _passwort():
        melde("FEHLER: MQTT_USER gesetzt, aber kein Passwort lesbar.")
        return 2
    sachen = hole_sachen()
    if sachen is None:
        return 2
    heute = date.today()
    liste = faellige(sachen, heute)
    mit_garantie = sum(1 for s in sachen if s.get("warranty_end"))
    if not liste:
        melde(f"nichts faellig ({len(sachen)} Sachen, {mit_garantie} mit Garantieende)")
        return 0
    misslungen = 0
    for t in liste:
        nachricht = {"quelle": "lager", "kennung": t["kennung"], "tage": t["tage"],
                     "ende": t["ende"], "text": text(t), "stichtag": heute.isoformat()}
        if sende(nachricht):
            melde("gemeldet:", nachricht["text"])
        else:
            misslungen += 1
    return 1 if misslungen else 0


if __name__ == "__main__":
    sys.exit(main())
