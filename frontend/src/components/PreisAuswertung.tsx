import { useCallback, useEffect, useState } from 'react';
import { api, fehlertext } from '../api';
import type { PreisAuswertungOut } from '../types';
import LadenZeichen from './LadenZeichen';
import LoadError from './LoadError';

/* Preis-Auswertung je Bereich (Aufgabe 177): Ausgaben je Monat und Kette,
   Verlust in Euro, Preis je Produkt, bei Sachen die Erloese aus Verkaeufen.
   Die Regeln, was zaehlt und was nicht, stehen am Dienst
   (app/services/preise.py); hier wird nichts nachgerechnet. */

export function fmtEur(v: number | null | undefined): string {
  if (v == null) return '–';
  return v.toLocaleString('de-DE', { style: 'currency', currency: 'EUR' });
}

/** Preis je Einheit mit so vielen Stellen, dass 0,0009 €/g nicht zu 0,00 € wird. */
function fmtJeEinheit(v: number, unit: string): string {
  const stellen = v >= 1 ? 2 : v >= 0.01 ? 3 : 4;
  return `${v.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: stellen })} €/${unit}`;
}

function fmtMonat(m: string): string {
  const [jahr, monat] = m.split('-').map(Number);
  return new Date(jahr, monat - 1, 1).toLocaleDateString('de-DE', { month: 'short', year: '2-digit' });
}

function fmtDatum(iso: string | null | undefined): string {
  return iso ? new Date(iso).toLocaleDateString('de-DE') : '–';
}

export default function PreisAuswertung({ bereich, sachen = false }: { bereich: string; sachen?: boolean }) {
  const [daten, setDaten] = useState<PreisAuswertungOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setDaten(await api.get<PreisAuswertungOut>(
        `/preise/auswertung?bereich=${encodeURIComponent(bereich)}&monate=12`,
      ));
    } catch (err) {
      setError(fehlertext(err));
    }
  }, [bereich]);

  useEffect(() => { load(); }, [load]);

  if (error) return <LoadError was="Die Preis-Auswertung" fehler={error} onRetry={load} />;
  if (!daten) return <p className="lade-hinweis" role="status">Wird geladen</p>;

  const monate = daten.monate.filter((m) => m.ausgaben > 0 || m.verlust > 0 || m.erloese > 0);
  const maxMonat = Math.max(1, ...daten.monate.map((m) => Math.max(m.ausgaben, m.erloese)));
  const nichts = daten.ausgaben_gesamt === 0 && daten.verlust_gesamt === 0
    && daten.erloese_gesamt === 0 && daten.preis_je_produkt.length === 0;

  if (nichts) {
    return (
      <div className="empty-state">
        <div className="empty-state-text">Noch keine Preise erfasst</div>
        <div className="empty-state-text" style={{ marginTop: 6, opacity: 0.8 }}>
          {sachen
            ? 'Kaufpreis und Erlös kommen aus dem Einbuch-Lauf und dem Verkauf.'
            : 'Beim Abschluss eines Einbuch-Laufs den Gesamtbetrag eingeben, dann füllt sich diese Seite.'}
        </div>
      </div>
    );
  }

  return (
    <div className="preis-auswertung">
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-row">
          <span className="card-row-label">Ausgaben, 12 Monate</span>
          <span className="card-row-wert">{fmtEur(daten.ausgaben_gesamt)}</span>
        </div>
        {!sachen && (
          <div className="card-row">
            <span className="card-row-label">Davon weggeworfen oder abgelaufen</span>
            <span className="card-row-wert">{fmtEur(daten.verlust_gesamt)}</span>
          </div>
        )}
        {sachen && (
          <div className="card-row">
            <span className="card-row-label">Erlöse aus Verkäufen</span>
            <span className="card-row-wert">{fmtEur(daten.erloese_gesamt)}</span>
          </div>
        )}
        {(daten.einkaeufe_ohne_betrag > 0 || daten.verlust_ohne_preis > 0) && (
          <div className="card-row preis-hinweis">
            {[
              daten.einkaeufe_ohne_betrag > 0
                ? `${daten.einkaeufe_ohne_betrag} Einkäufe ohne Gesamtbetrag, gezählt mit ihren Einzelpreisen (${fmtEur(daten.aus_einzelpreisen)})`
                : null,
              daten.verlust_ohne_preis > 0
                ? `${daten.verlust_ohne_preis} Verlustbuchungen ohne Preis, nicht in Euro gezählt`
                : null,
            ].filter(Boolean).join(' · ')}
          </div>
        )}
      </div>

      {monate.length > 0 && (
        <section className="expiry-section" aria-label="Je Monat">
          <h2 className="expiry-group-header">Je Monat</h2>
          {monate.map((m) => (
            <div key={m.monat} className="stat-bar-container">
              <div className="stat-bar-label">
                <span className="stat-bar-label-name">
                  {fmtMonat(m.monat)}
                  {m.einkaeufe > 0 && <span className="sache-teil"> · {m.einkaeufe} {m.einkaeufe === 1 ? 'Einkauf' : 'Einkäufe'}</span>}
                </span>
                <span className="stat-bar-label-value">
                  {fmtEur(m.ausgaben)}
                  {!sachen && m.verlust > 0 && <span className="sache-teil"> · {fmtEur(m.verlust)} verloren</span>}
                  {sachen && m.erloese > 0 && <span className="sache-teil"> · {fmtEur(m.erloese)} erlöst</span>}
                </span>
              </div>
              <div className="stat-bar-track">
                <div className="stat-bar-fill" style={{ width: `${Math.min(100, (m.ausgaben / maxMonat) * 100)}%` }} />
              </div>
            </div>
          ))}
        </section>
      )}

      {daten.je_kette.length > 0 && (
        <section className="expiry-section" aria-label="Je Laden">
          <h2 className="expiry-group-header">Je Laden</h2>
          <div className="card">
            {daten.je_kette.map((k) => (
              <div key={k.kette} className="card-row">
                <span className="card-row-label laden-mit-zeichen">
                  <LadenZeichen kette={k.kette} /> {k.einkaeufe} {k.einkaeufe === 1 ? 'Einkauf' : 'Einkäufe'}
                </span>
                <span className="card-row-wert">{fmtEur(k.ausgaben)}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {!sachen && daten.verlust_je_produkt.length > 0 && (
        <section className="expiry-section" aria-label="Verlust je Produkt">
          <h2 className="expiry-group-header">Verlust je Produkt</h2>
          <div className="card">
            {daten.verlust_je_produkt.map((v) => (
              <div key={`${v.product_id}-${v.unit}`} className="card-row">
                <span className="card-row-label">
                  {v.product_name}
                  <span className="sache-teil"> · {v.menge.toLocaleString('de-DE')} {v.unit}, {v.ereignisse}×</span>
                </span>
                <span className="card-row-wert">{fmtEur(v.euro)}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {!sachen && daten.preis_je_produkt.length > 0 && (
        <section className="expiry-section" aria-label="Preis je Produkt">
          <h2 className="expiry-group-header">Preis je Produkt</h2>
          <div className="card">
            {daten.preis_je_produkt.map((p) => (
              <div key={`${p.product_id}-${p.unit}`} className="card-row preis-zeile">
                <span className="card-row-label">
                  {p.product_name}
                  <span className="sache-teil">
                    {' · '}zuletzt {fmtJeEinheit(p.letzter, p.unit)}
                    {p.posten > 1 && <> · {fmtJeEinheit(p.tiefst, p.unit)} bis {fmtJeEinheit(p.hoechst, p.unit)}, {p.posten} Posten</>}
                  </span>
                </span>
                {p.tiefste_kette && (
                  <span className="card-row-wert laden-mit-zeichen" title="Günstigster Laden">
                    <LadenZeichen kette={p.tiefste_kette} />
                  </span>
                )}
              </div>
            ))}
          </div>
        </section>
      )}

      {sachen && daten.erloese.length > 0 && (
        <section className="expiry-section" aria-label="Verkäufe">
          <h2 className="expiry-group-header">Verkäufe</h2>
          <div className="card">
            {daten.erloese.map((e) => (
              <div key={e.id} className="card-row">
                <span className="card-row-label">
                  {e.name}
                  <span className="sache-teil">
                    {' · '}{fmtDatum(e.am)}
                    {e.plattform ? `, ${e.plattform}` : ''}
                    {e.kaufpreis != null ? `, gekauft für ${fmtEur(e.kaufpreis)}` : ''}
                  </span>
                </span>
                <span className="card-row-wert">{fmtEur(e.erloes)}</span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
