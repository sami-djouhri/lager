"""Stufe 7b: Verliehen an einen Kontakt, Mahnung als Kachelsatz.

Das Lager kennt nur die Kennung des Kontakts (Owner 2026-12-25): Kontakte
sind im Tresor nur im Geraet lesbar. Geprueft wird deshalb auch, dass nirgends
ein Name verlangt oder geliefert wird.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import Verlauf

KONTAKT = "3f0c7a52-1d2e-4b8a-9c11-000000000001"
ANDERER = "3f0c7a52-1d2e-4b8a-9c11-000000000002"


def _platz(client, name="Keller"):
    r = client.post("/api/plaetze", json={"name": name, "art": "raum"})
    assert r.status_code == 201, r.text
    return r.json()


def _sache(client, name="Akkuschrauber", **mehr):
    r = client.post("/api/electronics", json={"name": name, **mehr})
    assert r.status_code == 201, r.text
    return r.json()


def _technik(client, **params):
    return client.get("/api/electronics", params=params).json()["items"]


def _satz(client, schluessel="technik"):
    b = next(b for b in client.get("/api/bereiche").json() if b["schluessel"] == schluessel)
    return b["satz"]


def _verleihen(client, sid, an=KONTAKT):
    return client.post(f"/api/electronics/{sid}/verleihen", json={"an": an})


def _vor_tagen(db_session, sache_id, tage):
    v = db_session.execute(select(Verlauf).where(
        Verlauf.ziel == "sache", Verlauf.ziel_id == sache_id, Verlauf.feld == "verbleib",
        Verlauf.neu == "verliehen").order_by(Verlauf.id.desc())).scalars().first()
    v.am = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=tage)
    db_session.commit()


def test_verleihen_behaelt_den_platz_und_zurueck_legt_sie_hin(client):
    keller = _platz(client)
    s = _sache(client, platz_id=keller["id"])
    r = _verleihen(client, s["id"])
    assert r.status_code == 200, r.text
    a = r.json()
    assert (a["verbleib"], a["verliehen_an"], a["platz_id"]) == ("verliehen", KONTAKT, keller["id"])
    assert a["verliehen_seit"] is not None and a["mahnen"] is False
    # Verliehen ist nicht im Fach: die Platzliste zeigt es nicht als eingelagert.
    r = client.post(f"/api/electronics/{s['id']}/zurueck")
    assert r.status_code == 200, r.text
    a = r.json()
    assert (a["verbleib"], a["verliehen_an"], a["verliehen_seit"]) == ("eingelagert", None, None)


def test_zurueck_ohne_platz_landet_auf_dem_shopfloor(client):
    s = _sache(client)
    _verleihen(client, s["id"])
    a = client.post(f"/api/electronics/{s['id']}/zurueck").json()
    assert (a["verbleib"], a["shopfloor_grund"]) == ("shopfloor", None)


def test_zurueck_geht_nur_bei_verliehenem(client):
    s = _sache(client)
    r = client.post(f"/api/electronics/{s['id']}/zurueck")
    assert r.status_code == 422, r.text


def test_verliehen_ohne_kontakt_wird_abgelehnt(client):
    s = _sache(client)
    r = client.put(f"/api/electronics/{s['id']}", json={"verbleib": "verliehen"})
    assert r.status_code == 422, r.text
    assert "Kontakt" in r.text
    assert _verleihen(client, s["id"], an="").status_code == 422


def test_verliehen_ueber_das_formular_und_anderer_verbleib_loescht_den_kontakt(client):
    keller = _platz(client)
    s = _sache(client, platz_id=keller["id"])
    r = client.put(f"/api/electronics/{s['id']}", json={"verbleib": "verliehen", "verliehen_an": KONTAKT})
    assert r.status_code == 200, r.text
    assert r.json()["verliehen_an"] == KONTAKT
    # Ein Platzwechsel allein laesst die Sache verliehen und den Kontakt stehen.
    fach = _platz(client, "Dachboden")
    a = client.put(f"/api/electronics/{s['id']}", json={"platz_id": fach["id"]}).json()
    assert (a["verbleib"], a["verliehen_an"]) == ("verliehen", KONTAKT)
    a = client.put(f"/api/electronics/{s['id']}", json={"verbleib": "vermisst"}).json()
    assert (a["verbleib"], a["verliehen_an"]) == ("vermisst", None)


def test_im_einsatz_verliert_beim_verleihen_den_grund(client):
    s = _sache(client)
    client.put(f"/api/electronics/{s['id']}", json={"shopfloor_grund": "im_einsatz"})
    a = _verleihen(client, s["id"]).json()
    assert (a["verbleib"], a["shopfloor_grund"], a["in_active_use"]) == ("verliehen", None, False)


def test_weitergegeben_bleibt_verliehen_und_steht_im_verlauf(client, db_session):
    s = _sache(client)
    _verleihen(client, s["id"])
    a = _verleihen(client, s["id"], an=ANDERER).json()
    assert a["verliehen_an"] == ANDERER
    felder = [(v.feld, v.alt, v.neu) for v in db_session.execute(select(Verlauf).where(
        Verlauf.ziel == "sache", Verlauf.ziel_id == s["id"], Verlauf.feld == "verliehen_an"
    ).order_by(Verlauf.id)).scalars()]
    assert felder == [("verliehen_an", None, KONTAKT), ("verliehen_an", KONTAKT, ANDERER)]


def test_abgegangenes_laesst_sich_nicht_verleihen(client):
    s = _sache(client)
    client.post(f"/api/electronics/{s['id']}/abgang", json={"abgang": "weg"})
    assert _verleihen(client, s["id"]).status_code == 422


def test_nach_30_tagen_mahnt_der_kachelsatz_ohne_zu_blockieren(client, db_session):
    s = _sache(client)
    _verleihen(client, s["id"])
    # Frisch verliehen ist kein Thema der Startseite.
    assert _satz(client)["schluessel"] == "ruhig"
    _vor_tagen(db_session, s["id"], 31)
    assert _technik(client)[0]["mahnen"] is True
    satz = _satz(client)
    assert satz["schluessel"] == "verliehen_lange" and satz["blockiert"] is False
    assert "seit über 30 Tagen verliehen" in satz["text"]
    # Kein Name und keine Kennung im Satz: die Startseite kennt den Kontakt nicht.
    assert KONTAKT not in satz["text"]


def test_vermisst_geht_der_mahnung_vor(client, db_session):
    a, b = _sache(client), _sache(client, "Leiter")
    _verleihen(client, a["id"])
    _vor_tagen(db_session, a["id"], 40)
    client.put(f"/api/electronics/{b['id']}", json={"verbleib": "vermisst"})
    assert _satz(client)["schluessel"] == "vermisst"


def test_inventur_findet_verliehenes_im_fach_als_zurueck(client):
    fach = _platz(client, "Fach A")
    s = _sache(client, platz_id=fach["id"])
    _verleihen(client, s["id"])
    # Nicht gescannt: verliehen fehlt nicht.
    inv = client.post("/api/inventur", json={"platz_id": fach["id"], "stuecke": [], "posten": []}).json()
    assert inv["abweichungen"] == []
    inv = client.post("/api/inventur", json={"platz_id": fach["id"], "stuecke": [s["kennung"]],
                                             "posten": []}).json()
    [abw] = inv["abweichungen"]
    assert (abw["art"], abw["soll"]) == ("gefunden", "verliehen")
    r = client.post(f"/api/inventur/{inv['id']}/abweichung/{abw['nr']}", json={"entscheidung": "uebernehmen"})
    assert r.status_code == 200, r.text
    a = _technik(client)[0]
    assert (a["verbleib"], a["verliehen_an"]) == ("eingelagert", None)
