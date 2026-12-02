import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api, fehlertext } from '../api';
import type { InventurOut } from '../types';
import LoadError from '../components/LoadError';

/* Bestaetigungsliste der Inventur (Stufe 8): je Abweichung uebernehmen oder
   verwerfen. Was die Arten bedeuten, steht in app/services/inventur.py. */

const ART_TEXT: Record<string, (a: InventurOut['abweichungen'][number]) => string> = {
  fehlt: () => 'gehört hierher, nicht gesehen → als vermisst führen?',
  gefunden: () => 'galt als vermisst, ist hier → wieder eingelagert?',
  fremd: (a) => `gehört nach ${a.soll} → ${a.fach ? `nach ${a.ist}` : 'hierher'} umlagern?`,
  menge: (a) => `Menge ${fmt(a.ist)} statt ${fmt(a.soll)} ${String(a.vorschlag?.unit ?? '')} übernehmen?`,
  unbekannt: () => 'Code passt zu nichts im Bestand, nur ein Hinweis',
};

function fmt(v: unknown): string {
  return typeof v === 'number' ? v.toLocaleString('de-DE', { maximumFractionDigits: 2 }) : String(v ?? '');
}

const STATUS_TEXT: Record<string, string> = { uebernommen: 'übernommen', verworfen: 'verworfen', hinweis: 'Hinweis' };

export default function InventurListePage() {
  const [params] = useSearchParams();
  const neu = params.get('neu');
  const [liste, setListe] = useState<InventurOut[] | null>(null);
  const [erledigte, setErledigte] = useState<InventurOut[]>([]);
  const [fehler, setFehler] = useState<string | null>(null);
  const [laeuft, setLaeuft] = useState<string | null>(null);

  const laden = useCallback(async () => {
    setFehler(null);
    try {
      const alle = await api.get<InventurOut[]>('/inventur?offen=false');
      setListe(alle.filter((i) => i.zustand === 'offen'));
      setErledigte(alle.filter((i) => i.zustand !== 'offen').slice(0, 10));
    } catch (err) {
      setFehler(fehlertext(err));
    }
  }, []);

  useEffect(() => { laden(); }, [laden]);

  async function tun(schluessel: string, aufruf: Promise<unknown>) {
    setLaeuft(schluessel);
    setFehler(null);
    try {
      await aufruf;
      await laden();
    } catch (err) {
      setFehler(fehlertext(err));
    } finally {
      setLaeuft(null);
    }
  }

  if (fehler && !liste) return <div className="page"><LoadError was="Die Inventurliste" fehler={fehler} onRetry={laden} /></div>;
  if (!liste) return <div className="page loading">Inventuren werden geladen</div>;

  const neueInv = neu ? [...liste, ...erledigte].find((i) => String(i.id) === neu) : null;

  return (
    <div className="page">
      <Link to="/plaetze" className="page-bereich">Plätze</Link>
      <h1 className="page-title">Inventur</h1>
      <p className="seiten-satz">Abweichungen aus den Zählungen. Nichts ist gebucht, bis es hier übernommen wird.</p>

      {fehler && <div className="error">{fehler}</div>}
      {neueInv && neueInv.abweichungen.length === 0 && (
        <div className="toast success">{neueInv.platz_kennung} {neueInv.platz_pfad}: alles stimmt, nichts zu klären.</div>
      )}

      {liste.length === 0 && <div className="empty-state"><div className="empty-state-text">Keine offene Inventur</div></div>}

      {liste.map((inv) => (
        <section key={inv.id} className="expiry-group">
          <div className="expiry-group-header">
            <span className="platz-kennung">{inv.platz_kennung}</span> {inv.platz_pfad}
            <span className="sache-teil">
              {(inv.faecher ?? 1) > 1 ? `${inv.faecher} Fächer, ` : ''}{inv.gesehen_stuecke} von {inv.erwartet_sachen} Stücken gesehen, {inv.gezaehlt_posten} Posten gezählt
            </span>
          </div>
          {inv.abweichungen.map((a) => (
            <div key={a.nr} className={`expiry-item inventur-abweichung art-${a.art} status-${a.status}`}>
              <div className="expiry-item-info">
                <span className="expiry-item-name">{a.name}</span>
                {a.fach && <span className="expiry-item-detail">Fach {a.fach}</span>}
                <span className="expiry-item-detail">{(ART_TEXT[a.art] ?? (() => a.art))(a)}</span>
              </div>
              {a.status === 'offen' ? (
                <div className="inventur-knoepfe">
                  <button type="button" className="btn btn-sm btn-primary" disabled={laeuft != null}
                    onClick={() => tun(`${inv.id}-${a.nr}`, api.post(`/inventur/${inv.id}/abweichung/${a.nr}`, { entscheidung: 'uebernehmen' }))}>
                    Übernehmen
                  </button>
                  <button type="button" className="btn btn-sm btn-secondary" disabled={laeuft != null}
                    onClick={() => tun(`${inv.id}-${a.nr}`, api.post(`/inventur/${inv.id}/abweichung/${a.nr}`, { entscheidung: 'verwerfen' }))}>
                    Verwerfen
                  </button>
                </div>
              ) : (
                <span className="sache-teil">{STATUS_TEXT[a.status] ?? a.status}</span>
              )}
            </div>
          ))}
          <div className="inventur-knoepfe">
            <button type="button" className="btn btn-sm btn-still" disabled={laeuft != null}
              onClick={() => tun(`${inv.id}`, api.post(`/inventur/${inv.id}/verwerfen`))}>
              Ganze Inventur verwerfen
            </button>
          </div>
        </section>
      ))}

      {erledigte.length > 0 && (
        <details className="expiry-section abgaenge">
          <summary className="expiry-group-header">Erledigt ({erledigte.length})</summary>
          {erledigte.map((inv) => (
            <div key={inv.id} className="expiry-item">
              <div className="expiry-item-info">
                <span className="expiry-item-name"><span className="platz-kennung">{inv.platz_kennung}</span> {inv.platz_pfad}</span>
                <span className="expiry-item-detail">
                  {new Date(inv.begonnen_am).toLocaleDateString('de-DE')} · {inv.abweichungen.length} Abweichungen · {inv.zustand}
                </span>
              </div>
            </div>
          ))}
        </details>
      )}
    </div>
  );
}
