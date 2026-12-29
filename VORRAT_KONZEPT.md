# Vorrat: Keller streng, Wohnung geschätzt

Konzept für Aufgabe 59caf43a. Grundlage sind die Owner-Runden vom 26.12.
(L1 bis L8, R5 bis R7) und vom 28.12. (T1.1). Bauweg: zuerst der Keller
streng mit Scan in der App, danach die Wohnungsschätzung, dann die Kennzahlen.
Gesperrt wird nichts, solange keine echten Buchungen vorliegen (Stand 28.12.:
`lager_buchungen` 0 seit Bestehen).

## Begriffe

| Begriff | Bedeutung |
|---|---|
| **Artikel** | ein `product`, nicht eine Warengruppe: Basmati von Marke A ist ein anderer Artikel als Milchreis. Erkannt am Strichcode der Verpackung oder an einem eigenen Artikeletikett |
| **Packung** | ein `stock_entry` mit Artikel, MHD, Platz und Menge |
| **Keller** | jeder Platz unter einem Raum mit dem Merkmal *streng*. Hier zählt jede Buchung, der Bestand ist die Wahrheit |
| **Wohnung** | alles ohne *streng*. Der Bestand ist eine Schätzung und wird wöchentlich korrigiert |
| **Gefriertruhe** | gibt es noch nicht (steht auf der Sparliste in Saganta Finanzen). Wird ein Fach mit *streng*, Regeln wie im Keller |

## 1. Keller streng

**Merkmal *streng* am Platz.** Ein neues Feld `streng` an `platz`, vererbt an
alle Plätze darunter, nach demselben Muster wie `gilt_angebrochen`
(Kühlschrank). Ein Bereich oder eine Warengruppe wäre die falsche Achse: Reis
im Keller ist streng, derselbe Reis in der Küche ist geschätzt.

**Jede Packung eine Zeile** (R5.1). Im Keller legt jeder Scan beim Einlagern eine
eigene Zeile an. Die bisherige Regel aus den Läufen („derselbe Scan im selben
Lauf erhöht die Menge, solange MHD und Platz gleich sind“) gilt nur noch
außerhalb von *streng*. Grund: Eine ganze Packung, die rausgeht, schließt genau
diesen Posten. Bei drei zusammengelegten Packungen müsste das Lager raten,
welche gemeint ist.

**FEFO beim Auslagern.** Wird ein Artikel gescannt und es liegen mehrere
Packungen davon, wählt das Lager die mit dem frühesten MHD. Die bestehende
MHD-Rückfrage bleibt für den Fall, dass der Bediener eine bestimmte Packung
in der Hand hat. Sie ist ein Knopf in der Quittung und hält den nächsten Scan
nicht auf.

**Portionen** (R6.3). Selbst abgewogene Portionen tragen dasselbe
Artikeletikett oder den Strichcode der Originalverpackung. Die Menge wird beim
Buchen in der App eingegeben. Eine Teilentnahme senkt `quantity`, die Zeile
bleibt mit dem Rest im Fach.

## 2. Ein Scan-Eingang für alle Geräte

Heute aus der App, später vom festen Kellerscanner (ESP32 mit Scanmodul, altes
Handy oder zwei Scanner wie an der Kasse, je Richtung einer; R5.4, R7.1).

- **Kein zweiter Weg neben dem Postausgang.** Die App schickt jede Buchung als
  `POST /api/schritte` mit eigener Kennung, damit jeder Scan genau einmal
  bucht, auch wenn er offline im Keller entstand. Der Scan wird eine neue
  Schritt-Art `scan` mit `{modus: einlagern|auslagern, code, geraet}`. Ein
  fester Scanner ohne eigenen Speicher bekommt eine dünne Route `POST /api/scan`,
  die denselben Schritt mit einer Kennung aus Gerät und Zählerstand anlegt.
- **Beide Reihenfolgen** (R6.2): Wie heute entscheidet der Dienst am Präfix,
  was gescannt wurde (`L-` Platz, Ziffern in EAN-Länge Strichcode, eigenes
  Artikeletikett). Ein Platz gilt, bis ein anderer Platz gescannt wird.
  „Fach, Artikel, Artikel, Artikel“ und „Artikel, Fach“ führen zum selben
  Ergebnis.
- **Zustand je Gerät**: Modus und zuletzt gescannter Platz hängen am Gerät,
  nicht an einer Browser-Sitzung. Ein Scanner ohne Bildschirm hat keine.
- **Antwort fürs Gerät**: ein kurzes Ergebnis (`ok`, `rueckfrage`, `unbekannt`)
  mit einem Satz Text, daraus macht ein Gerät ohne Bildschirm Ton oder LED.
  Rückfragen landen wie heute unter Klären (`/klaeren` im Web, Liste in der App).
- Ein fester Scanner meldet sich mit einem eigenen Geräteschlüssel, nicht mit
  dem Owner-Konto. Er darf nur scannen, nicht lesen.

## 3. Keller raus heißt Wohnung, nicht verbraucht

Abgelehnt (L-Runde): „Raus aus dem Keller = verbraucht“, weil MealPrep dann
die frischen Sachen in der Wohnung nicht kennt. Ausgelagert wird deshalb auf
den Platz **Wohnung** (geschätzt). Die Packung wechselt nur den Platz,
das Bewegungsjournal zeigt das als Bewegung, nicht als Abgang.

## 4. Wohnung geschätzt

- **Verbrauchsdauer lernen** (R6.1): Wie lange eine Packung eines Artikels in
  der Wohnung hält, ergibt sich aus den Abständen der Kellerentnahmen dieses
  Artikels. Solange es zu wenige Abstände gibt, gilt eine Vorgabe je
  Warengruppe.
- **Schätzung**: Eine Packung in der Wohnung gilt nach
  `ausgelagert + Verbrauchsdauer` als wahrscheinlich verbraucht. Was dann
  geschieht, ist offene Frage A.
- **MealPrep fragt nur bei Zweifel** nach, also wenn ein Rezept eine Packung
  einplant, deren Schätzung kippt.
- **Essentials-Knopf „ist alle“** bleibt der schnelle Weg für die Wohnung.
- **Wöchentlicher Kühlschrank-Blick** (R6.4): eine Aufgabe neben dem Putzen
  mit Link auf eine Prüfliste der geschätzten Wohnungsartikel. Je Zeile drei
  Knöpfe: noch da, weg, MHD aussortiert. „Weg“ bucht `verbraucht`,
  „aussortiert“ bucht `abgelaufen`.

## 5. Kennzahlen (R7.4)

- **Verlust in Euro**: Summe über Abgänge mit Grund `weggeworfen` oder
  `abgelaufen`, je Abgang `menge × preis / eingangsmenge`. Packungen ohne Preis
  zählen in einer eigenen Zeile „ohne Preis“, sie werden nie geschätzt. Saganta
  Finanzen bekommt dieselbe Zahl je Monat.
- **Vorratstage gesamt**: Wie lange der Kellerbestand reicht. Berechnung ist
  offene Frage C.

## 6. Bauabschnitte

| # | Inhalt | Berührt |
|---|---|---|
| K1 ✅ | `platz.streng` (Migration 0026, vererbt), eine Zeile je Packung unter *streng*, FEFO; Schalter auf der Platzseite im Web (28.12.) | lager |
| K2 | Schritt-Art `scan` mit Geräte-Zustand, beide Reihenfolgen, Modus Einlagern und Auslagern; App nutzt ihn | lager, Lager-App |
| K3 ✅ | Auslagern aus dem Keller auf den Raum Wohnung, Journal zeigt Bewegung; Kellerposten haben beim Auslagern Vorrang (28.12.) | lager |
| W1 | Verbrauchsdauer je Artikel, Vorgabe je Warengruppe, Schätzung | lager, MealPrep |
| W2 | Prüfliste und wöchentliche Aufgabe Kühlschrank-Blick | lager, Aufgaben-Dienst |
| Z1 (teils) | Vorratstage ✅ (28.12., `GET /api/stats/vorratstage`, Zeile auf der Statistikseite); Verlust in Euro je Monat gab es schon (`/api/preise/auswertung`); offen: Monatszahl an Finanzen | lager, finanzen |
| G1 | fester Kellerscanner: Route `/api/scan`, Geräteschlüssel (später) | lager, Gerät |

Berührt auch: bd80f307 (Etiketten), 82fdd613 (Zutatenkatalog), a6d9cc5f (Bon).

## Entschieden am 28.12. (vorher offene Fragen)

- **A Schätzung abgelaufen:** Die Packung kommt auf die Prüfliste des
  wöchentlichen Kühlschrank-Blicks und zählt für MealPrep und den
  Mindestbestand schon nicht mehr. Gebucht wird erst beim Blick (noch da, weg,
  aussortiert); „noch da“ verlängert die Schätzung um eine Verbrauchsdauer.
- **B Auslagern ohne bekannte Packung:** Das Lager legt die Packung als
  Korrektur an (im Journal Art `korrektur`, Grund „nicht eingelagert“) und
  lagert sie sofort in die Wohnung aus. Der Scan hält nicht an.
- **C Vorratstage:** Für jeden Essential (`min_stock > 0`) Kellerbestand durch
  mittleren Tagesverbrauch; gezeigt wird der kleinste Wert mit seinem Artikel.
  Ein Essential ohne genug Verbrauchsdaten zählt nicht mit und wird genannt
  („noch ohne Verlauf“), statt eine Zahl zu raten. Mengen nur je Einheit, nie
  über Einheiten summiert.
  Gebaut 28.12. mit diesen Festlegungen (`app/services/vorratstage.py`):
  Verbrauch heißt Kellerentnahme (Platzwechsel aus *streng* heraus, Menge =
  Eingangsmenge der Packung, eine zurückgenommene Entnahme zählt nicht);
  Tagesverbrauch = Menge nach der ersten Entnahme durch die Tage zwischen
  erster und letzter, Fenster 90 Tage; „genug“ heißt mindestens drei
  Entnahmen über mindestens sieben Tage.
- **D Einlagern ohne offenen Posten (K2, Owner 28.12.):** neu Eingekauftes soll
  möglichst schnell im Keller liegen, Einlagern und Einbuchen für Lebensmittel
  dürfen deshalb ein Scan sein: gibt es keinen offenen Posten, bucht der Scan
  neu ein, mit dem Platz des Geräts. Bedingung: nicht durcheinanderkommen, also
  ein offener Posten (Bon, Einkauf) geht immer vor, und die Quittung sagt, ob
  eingelagert oder neu eingebucht wurde.
