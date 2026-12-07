import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, fehlertext } from '../api';
import type { EssentialOut, NachkaufOut } from '../types';
import { useBereiche, weg } from '../bereich/kontext';
import LoadError from '../components/LoadError';
import { menge } from '../einheiten';

const datum = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleDateString('de-DE') : '';

const eur = (wert: number) =>
  wert.toLocaleString('de-DE', { style: 'currency', currency: 'EUR' });

function packungSatz(p: EssentialOut['posten'][number]): string {
  if (!p.mhd) return 'ohne MHD';
  if (p.abgelaufen) return `abgelaufen am ${datum(p.mhd)}`;
  if (p.faellig) return `jetzt verplanen, MHD ${datum(p.mhd)}`;
  return `verplanen ab ${datum(p.verplanen_ab)}, MHD ${datum(p.mhd)}`;
}

export default function ImmerImHausPage() {
  const { bereiche } = useBereiche();
  const [liste, setListe] = useState<EssentialOut[] | null>(null);
  const [nachkauf, setNachkauf] = useState<NachkaufOut | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);

  const laden = useCallback(async () => {
    setFehler(null);
    try {
      const [l, n] = await Promise.all([
        api.get<EssentialOut[]>('/vorrat/immer-im-haus'),
        api.get<NachkaufOut>('/vorrat/nachkauf'),
      ]);
      setListe(l);
      setNachkauf(n);
    } catch (err) {
      setFehler(fehlertext(err));
    }
  }, []);

  useEffect(() => {
    laden();
  }, [laden]);

  const bereichName = (s: string) => bereiche.find((b) => b.schluessel === s)?.name ?? s;
  const gruppen = (liste ?? []).reduce<Record<string, EssentialOut[]>>((acc, e) => {
    (acc[e.bereich] ??= []).push(e);
    return acc;
  }, {});

  return (
    <div className="page">
      <Link to="/" className="page-bereich">Lager</Link>
      <h1 className="page-title">Immer im Haus</h1>
      <p className="seiten-satz">
        Alles mit Mindestbestand. MealPrep plant jede Packung vor ihrem MHD ein, was
        darunter fällt, kommt auf die Einkaufsliste.
      </p>

      {fehler && <LoadError was="Immer im Haus" fehler={fehler} onRetry={laden} />}
      {!liste && !fehler && <p className="lade-hinweis" role="status">Wird geladen</p>}

      {liste && liste.length === 0 && (
        <div className="empty-state">
          <div className="empty-state-text">
            Noch nichts. Am Produkt einen Mindestbestand setzen, etwa eine Dose Thunfisch.
          </div>
          <Link to={weg('lebensmittel', 'produkte')} className="bereich-nebenweg">Produkte</Link>
        </div>
      )}

      {liste && liste.length > 0 && (
        <div className="expiry-section">
          {Object.entries(gruppen).map(([bereich, eintraege]) => (
            <div key={bereich} className="expiry-group">
              <div className="expiry-group-header">{bereichName(bereich)} ({eintraege.length})</div>
              {eintraege.map((e) => (
                <Link key={e.product_id} to={weg(e.bereich, 'bestand')} className="expiry-item">
                  <div className="expiry-item-info">
                    <span className="expiry-item-name">{e.product_name}</span>
                    <span className="expiry-item-detail">
                      {menge(e.bestand, e.unit)} da, mindestens {menge(e.min_stock, e.unit)}
                      {e.unter_minimum ? ', fehlt' : ''}
                    </span>
                    {e.posten.map((p) => (
                      <span key={p.id} className={`expiry-item-detail${p.faellig || p.abgelaufen ? ' satz-bald' : ''}`}>
                        {menge(p.menge, p.unit)}{p.angebrochen ? ' (offen)' : ''}: {packungSatz(p)}
                      </span>
                    ))}
                  </div>
                </Link>
              ))}
            </div>
          ))}
        </div>
      )}

      {nachkauf && nachkauf.positionen.length > 0 && (
        <section className="regal" aria-labelledby="nachkauf-titel">
          <h2 id="nachkauf-titel" className="regal-titel">Nachkauf bis {datum(nachkauf.bis)}</h2>
          <div className="expiry-section">
            {nachkauf.positionen.map((p) => (
              <div key={p.product_id} className="expiry-item">
                <div className="expiry-item-info">
                  <span className="expiry-item-name">{p.product_name}</span>
                  <span className="expiry-item-detail">
                    {menge(p.menge, p.unit)}, {p.jetzt ? 'jetzt (steht auf der Einkaufsliste)' : `ab ${datum(p.am)}`}
                    {p.euro != null ? `, etwa ${eur(p.euro)}` : ', noch ohne Preis'}
                  </span>
                </div>
              </div>
            ))}
          </div>
          <p className="regal-hinweis">
            Jetzt etwa {eur(nachkauf.jetzt_eur)}, demnächst etwa {eur(nachkauf.demnaechst_eur)}
            {nachkauf.demnaechst_ohne_preis > 0 ? ` (${nachkauf.demnaechst_ohne_preis} ohne Preis)` : ''}.
          </p>
        </section>
      )}
    </div>
  );
}
