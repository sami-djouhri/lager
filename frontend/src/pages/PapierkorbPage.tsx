import { useCallback, useEffect, useState } from 'react';
import { api, fehlertext } from '../api';
import LoadError from '../components/LoadError';
import { type PapierkorbEintrag, zurueckholen } from '../components/RueckgaengigLeiste';

const ART: Record<PapierkorbEintrag['art'], string> = {
  produkt: 'Produkt', posten: 'Posten', sache: 'Stück', platz: 'Platz',
};

const datum = (iso: string) =>
  new Date(iso).toLocaleDateString('de-DE', { day: 'numeric', month: 'long', timeZone: 'Europe/Berlin' });

export default function PapierkorbPage() {
  const [eintraege, setEintraege] = useState<PapierkorbEintrag[] | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);

  const laden = useCallback(() => {
    setFehler(null);
    api.get<PapierkorbEintrag[]>('/papierkorb').then(setEintraege).catch((e) => setFehler(fehlertext(e)));
  }, []);
  useEffect(laden, [laden]);

  async function zurueck(e: PapierkorbEintrag) {
    try { await zurueckholen(e.id, e.art); laden(); } catch (err) { setFehler(fehlertext(err)); }
  }
  async function weg(e: PapierkorbEintrag) {
    try { await api.del(`/papierkorb/${e.id}`); laden(); } catch (err) { setFehler(fehlertext(err)); }
  }

  return (
    <div className="page">
      <h1 className="page-title">Papierkorb</h1>
      <p className="hinweis">Gelöschtes bleibt 30 Tage hier und kommt mit Kennung und Fotos zurück.</p>
      {fehler && <LoadError was="Der Papierkorb" fehler={fehler} onRetry={laden} />}
      {eintraege && eintraege.length === 0 && <p className="leer">Der Papierkorb ist leer.</p>}
      {eintraege && eintraege.length > 0 && (
        <ul className="papierkorb-liste">
          {eintraege.map((e) => (
            <li key={e.id} className="papierkorb-zeile">
              <span className="papierkorb-text">
                <strong>{e.titel || 'Ohne Namen'}</strong>
                <small>{ART[e.art] ?? e.art} · gelöscht am {datum(e.geloescht_am)}, endgültig weg am {datum(e.endgueltig_am)}</small>
              </span>
              <button type="button" className="btn btn-primary" onClick={() => zurueck(e)}>Zurückholen</button>
              <button type="button" className="btn" onClick={() => weg(e)}>Endgültig löschen</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
