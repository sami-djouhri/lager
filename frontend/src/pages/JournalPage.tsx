import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, fehlertext } from '../api';
import type { BewegungOut, JournalOut } from '../types';
import { useBereiche } from '../bereich/kontext';
import LoadError from '../components/LoadError';
import { menge } from '../einheiten';

const ARTEN: { schluessel: string; name: string }[] = [
  { schluessel: 'eingang', name: 'Eingang' },
  { schluessel: 'abgang', name: 'Abgang' },
  { schluessel: 'bewegung', name: 'Bewegung' },
  { schluessel: 'korrektur', name: 'Korrektur' },
];
const ZEITRAEUME = [7, 30, 90];

const tag = (iso: string) =>
  new Date(iso).toLocaleDateString('de-DE', { weekday: 'short', day: 'numeric', month: 'long' });
const uhr = (iso: string) =>
  new Date(iso).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });

// Der Dienst liefert UTC ohne Zone; ohne das Z laese der Browser Ortszeit.
const utc = (iso: string) => (/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);

function weg(b: BewegungOut): string | null {
  if (b.von && b.nach) return `${b.von} → ${b.nach}`;
  if (b.nach) return `nach ${b.nach}`;
  if (b.von) return `aus ${b.von}`;
  return null;
}

export default function JournalPage() {
  const { bereiche } = useBereiche();
  const [tage, setTage] = useState(30);
  const [bereich, setBereich] = useState<string | null>(null);
  const [art, setArt] = useState<string | null>(null);
  const [journal, setJournal] = useState<JournalOut | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);

  const laden = useCallback(async () => {
    setFehler(null);
    const q = new URLSearchParams({ tage: String(tage) });
    if (bereich) q.set('bereich', bereich);
    if (art) q.set('art', art);
    try {
      setJournal(await api.get<JournalOut>(`/journal?${q}`));
    } catch (err) {
      setFehler(fehlertext(err));
    }
  }, [tage, bereich, art]);

  useEffect(() => {
    laden();
  }, [laden]);

  const bereichName = (s: string | null | undefined) =>
    (s && bereiche.find((b) => b.schluessel === s)?.name) || null;
  const tage_ = (journal?.eintraege ?? []).reduce<[string, BewegungOut[]][]>((acc, b) => {
    const t = tag(utc(b.am));
    if (acc.length && acc[acc.length - 1][0] === t) acc[acc.length - 1][1].push(b);
    else acc.push([t, [b]]);
    return acc;
  }, []);

  return (
    <div className="page">
      <Link to="/" className="page-bereich">Lager</Link>
      <h1 className="page-title">Journal</h1>
      <p className="seiten-satz">
        Jede Bewegung im Lager: Eingang, Umlagern, Herausnehmen, Verbrauch, Verkauf und Korrekturen.
      </p>

      <div className="filter-chips" aria-label="Zeitraum">
        {ZEITRAEUME.map((t) => (
          <button key={t} type="button" className={`chip${tage === t ? ' active' : ''}`}
            aria-pressed={tage === t} onClick={() => setTage(t)}>
            {t} Tage
          </button>
        ))}
      </div>
      <div className="filter-chips" aria-label="Bereich">
        <button type="button" className={`chip${bereich === null ? ' active' : ''}`}
          aria-pressed={bereich === null} onClick={() => setBereich(null)}>
          Alle Bereiche
        </button>
        {bereiche.map((b) => (
          <button key={b.schluessel} type="button"
            className={`chip${bereich === b.schluessel ? ' active' : ''}`}
            aria-pressed={bereich === b.schluessel} onClick={() => setBereich(b.schluessel)}>
            {b.name}
          </button>
        ))}
      </div>
      <div className="filter-chips" aria-label="Art">
        <button type="button" className={`chip${art === null ? ' active' : ''}`}
          aria-pressed={art === null} onClick={() => setArt(null)}>
          Alles
        </button>
        {ARTEN.map((a) => (
          <button key={a.schluessel} type="button"
            className={`chip${art === a.schluessel ? ' active' : ''}`}
            aria-pressed={art === a.schluessel} onClick={() => setArt(a.schluessel)}>
            {a.name}{journal ? ` (${journal.zaehler[a.schluessel] ?? 0})` : ''}
          </button>
        ))}
      </div>

      {fehler && <LoadError was="Das Journal" fehler={fehler} onRetry={laden} />}
      {!journal && !fehler && <p className="lade-hinweis" role="status">Wird geladen</p>}

      {journal && journal.eintraege.length === 0 && (
        <div className="empty-state">
          <div className="empty-state-text">In den letzten {journal.tage} Tagen hat sich hier nichts bewegt.</div>
        </div>
      )}

      {tage_.length > 0 && (
        <div className="expiry-section">
          {tage_.map(([t, zeilen]) => (
            <div key={t} className="expiry-group">
              <div className="expiry-group-header">{t}</div>
              {zeilen.map((b, i) => {
                const w = weg(b);
                const bn = bereich ? null : bereichName(b.bereich);
                return (
                  <div key={`${b.ziel}-${b.ziel_id}-${b.am}-${i}`} className="expiry-item">
                    <div className="expiry-item-info">
                      <span className="expiry-item-name">{b.name}</span>
                      <span className={`expiry-item-detail${b.art === 'korrektur' ? ' satz-bald' : ''}`}>
                        {uhr(utc(b.am))} {b.was}
                        {b.menge != null && b.unit ? `, ${menge(b.menge, b.unit)}` : ''}
                        {bn ? ` · ${bn}` : ''}
                      </span>
                      {w && <span className="expiry-item-detail">{w}</span>}
                    </div>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      )}
      {journal?.gekuerzt && (
        <p className="regal-hinweis">Gezeigt werden die neuesten {journal.eintraege.length}. Für ältere den Zeitraum oder Bereich enger wählen.</p>
      )}
    </div>
  );
}
