import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, fehlertext } from '../api';
import { useBereich, weg } from '../bereich/kontext';
import Kopf from '../bereich/Kopf';
import LoadError from '../components/LoadError';
import type { RegalBuchOut, RegalOut } from '../types';

type Ordnung = 'autor' | 'titel' | 'fach' | 'neu';

const ORDNUNGEN: Record<Ordnung, string> = {
  autor: 'Autor', titel: 'Titel', fach: 'Fach', neu: 'Zuletzt eingebucht',
};

function falte(text: string | null | undefined): string {
  return (text ?? '').toLocaleLowerCase('de').normalize('NFD').replace(/[\u0300-\u036f]/g, '');
}

function passt(b: RegalBuchOut, suche: string): boolean {
  const woerter = falte(suche).split(/\s+/).filter(Boolean);
  if (!woerter.length) return true;
  const text = falte([b.titel, b.autor, b.isbn, b.platz_pfad, b.kennung, b.verlag].join(' '));
  return woerter.every((w) => text.includes(w));
}

function gruppe(b: RegalBuchOut, ordnung: Ordnung): string {
  if (ordnung === 'autor') return b.autor_sortiert || 'Ohne Autor';
  if (ordnung === 'fach') return b.platz_pfad || 'Noch nicht eingelagert';
  if (ordnung === 'titel') return (b.titel.trim()[0] ?? '#').toLocaleUpperCase('de');
  return '';
}

function vergleich(ordnung: Ordnung) {
  const deutsch = (a: string, b: string) => a.localeCompare(b, 'de');
  return (a: RegalBuchOut, b: RegalBuchOut) => {
    if (ordnung === 'neu') return (b.eingebucht ?? '').localeCompare(a.eingebucht ?? '') || b.id - a.id;
    const erst = deutsch(gruppe(a, ordnung), gruppe(b, ordnung));
    if (erst) return erst;
    if (ordnung === 'autor') return String(a.jahr ?? '').localeCompare(String(b.jahr ?? '')) || deutsch(a.titel, b.titel);
    return deutsch(a.titel, b.titel);
  };
}

export default function RegalPage() {
  const { schluessel } = useBereich();
  const [daten, setDaten] = useState<RegalOut | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);
  const [suche, setSuche] = useState('');
  const [ordnung, setOrdnung] = useState<Ordnung>('autor');

  const laden = useCallback(async () => {
    setFehler(null);
    try {
      setDaten(await api.get<RegalOut>('/buecher'));
    } catch (err) {
      setFehler(fehlertext(err));
    }
  }, []);

  useEffect(() => {
    laden();
  }, [laden]);

  const gruppen = useMemo(() => {
    const liste = (daten?.buecher ?? []).filter((b) => passt(b, suche)).sort(vergleich(ordnung));
    const aus: [string, RegalBuchOut[]][] = [];
    for (const b of liste) {
      const g = gruppe(b, ordnung);
      if (aus.length && aus[aus.length - 1][0] === g) aus[aus.length - 1][1].push(b);
      else aus.push([g, [b]]);
    }
    return aus;
  }, [daten, suche, ordnung]);
  const treffer = gruppen.reduce((n, [, l]) => n + l.length, 0);

  return (
    <div className="page">
      <Kopf titel="Bücherregal" />

      <div className="lauf-knoepfe">
        <Link to={weg(schluessel, 'lauf')} className="btn btn-primary">Bücher einbuchen</Link>
      </div>

      {fehler && <LoadError was="Das Bücherregal" fehler={fehler} onRetry={laden} />}
      {!daten && !fehler && <p className="lade-hinweis" role="status">Wird geladen</p>}

      {daten?.medien_aus && (
        <p className="seiten-satz" role="status">
          medien antwortet gerade nicht. Autor, Jahr und Verlag fehlen, bis es wieder läuft;
          die Bücher und ihre Fächer stehen hier trotzdem.
        </p>
      )}

      {daten && daten.anzahl === 0 && (
        <div className="empty-state">
          <div className="empty-state-text">
            Noch kein Buch eingebucht. Im <Link to={weg(schluessel, 'lauf')}>Einbuch-Lauf</Link> erst
            das Fach scannen, dann die ISBN eines Buchs nach dem anderen.
          </div>
        </div>
      )}

      {daten && daten.anzahl > 0 && (
        <>
          <div className="summary-tiles">
            <div className="summary-tile">
              <div className="tile-value">{daten.anzahl}</div>
              <div className="tile-label">{daten.anzahl === 1 ? 'Buch' : 'Bücher'}</div>
              {daten.titel !== daten.anzahl && <div className="tile-fuss">{daten.titel} Titel</div>}
            </div>
            <div className="summary-tile">
              <div className="tile-value">{daten.ohne_platz}</div>
              <div className="tile-label">ohne Fach</div>
            </div>
            <div className="summary-tile">
              <div className="tile-value">{daten.titel_offen}</div>
              <div className="tile-label">Titel fehlt</div>
              {daten.titel_offen > 0 && <div className="tile-fuss">wird nachgetragen oder am Stück geändert</div>}
            </div>
          </div>

          <div className="form-group">
            <input type="search" className="form-input" aria-label="Im Regal suchen"
              placeholder="Titel, Autor, ISBN oder Fach" value={suche}
              onChange={(e) => setSuche(e.target.value)} />
          </div>
          <div className="filter-chips" role="group" aria-label="Ordnen nach">
            {(Object.keys(ORDNUNGEN) as Ordnung[]).map((o) => (
              <button key={o} type="button" className={ordnung === o ? 'chip active' : 'chip'}
                aria-pressed={ordnung === o} onClick={() => setOrdnung(o)}>{ORDNUNGEN[o]}</button>
            ))}
          </div>

          {treffer === 0 && <p className="seiten-satz">Kein Buch passt zu „{suche}“.</p>}

          <div className="expiry-section">
            {gruppen.map(([name, liste]) => (
              <div key={name || 'alle'} className="expiry-group">
                {name && <div className="expiry-group-header">{name} ({liste.length})</div>}
                {liste.map((b) => (
                  <Link key={b.id} to={`${weg(schluessel)}#${b.kennung}`} className="expiry-item">
                    <div className="expiry-item-info">
                      <span className="expiry-item-name">
                        {b.titel_offen ? `${b.titel} (Titel fehlt)` : b.titel}
                        {b.teil ? ` · ${b.teil}` : ''}
                      </span>
                      <span className="expiry-item-detail">
                        {[b.autor, b.jahr, [b.verlag, b.auflage].filter(Boolean).join(', '), b.einband]
                          .filter(Boolean).join(' · ')}
                      </span>
                      <span className="expiry-item-detail">
                        {[
                          b.platz_pfad ?? 'noch nicht eingelagert',
                          (b.exemplare ?? 1) > 1 ? `${b.exemplare} Exemplare` : '',
                          b.digital ? 'auch als eBook' : '',
                        ].filter(Boolean).join(' · ')}
                      </span>
                    </div>
                    <span className="platz-kennung">{b.kennung}</span>
                  </Link>
                ))}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
