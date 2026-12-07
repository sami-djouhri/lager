import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { Link } from 'react-router-dom';
import { api, fehlertext } from '../api';
import type { PlatzOut, WerkstattEinbuchenOut, WerkstattOut } from '../types';
import { ladePlaetze, platzKennungAus } from '../plaetze';
import Kopf from '../bereich/Kopf';
import LoadError from '../components/LoadError';
import Icon from '../components/Icon';
import Scanner from '../components/Scanner';
import { rueckgaengigAnbieten, ZURUECKGEHOLT } from '../components/RueckgaengigLeiste';

type Ding = WerkstattOut['faecher'][number]['dinge'][number];

export default function WerkstattPage() {
  const [daten, setDaten] = useState<WerkstattOut | null>(null);
  const [plaetze, setPlaetze] = useState<PlatzOut[]>([]);
  const [fehler, setFehler] = useState<string | null>(null);
  const [platzId, setPlatzId] = useState<number | null>(null);
  const [name, setName] = useState('');
  const [sendet, setSendet] = useState(false);
  const [quittung, setQuittung] = useState<string | null>(null);
  const [scannerOffen, setScannerOffen] = useState(false);
  const [offen, setOffen] = useState<number | null>(null);
  const eingabe = useRef<HTMLTextAreaElement>(null);

  const laden = useCallback(async () => {
    setFehler(null);
    try {
      const [d, p] = await Promise.all([api.get<WerkstattOut>('/werkstatt'), ladePlaetze()]);
      setDaten(d);
      setPlaetze(p);
    } catch (err) {
      setFehler(fehlertext(err));
    }
  }, []);

  useEffect(() => {
    laden();
    window.addEventListener(ZURUECKGEHOLT, laden);
    return () => window.removeEventListener(ZURUECKGEHOLT, laden);
  }, [laden]);

  // Faecher zuerst: dort liegt Werkstatt-Material; Raeume und Kisten gehen auch.
  const ziele = [...plaetze].sort((a, b) => Number(b.art === 'fach') - Number(a.art === 'fach')
    || a.pfad.localeCompare(b.pfad));
  const ziel = plaetze.find((p) => p.id === platzId) ?? null;

  async function buchen(e?: React.FormEvent) {
    e?.preventDefault();
    // Eingefuegter Text mit mehreren Zeilen wird zu mehreren Dingen.
    const namen = name.split(/\r?\n/).map((n) => n.trim()).filter(Boolean);
    if (!namen.length || sendet) return;
    setSendet(true);
    try {
      const aus = await api.post<WerkstattEinbuchenOut>('/werkstatt', { namen, platz_id: platzId });
      const wo = aus.pfad || 'ohne Fach';
      const teile = [];
      if (aus.neu.length) teile.push(`${aus.neu.map((d) => d.name).join(', ')} → ${wo}`);
      if (aus.schon_da.length) teile.push(`schon da: ${aus.schon_da.join(', ')}`);
      setQuittung(teile.join(' · '));
      setName('');
      await laden();
    } catch (err) {
      setQuittung(null);
      setFehler(fehlertext(err));
    } finally {
      setSendet(false);
      eingabe.current?.focus();
    }
  }

  function gescannt(code: string) {
    const k = platzKennungAus(code);
    const platz = k ? plaetze.find((p) => p.kennung === k) : undefined;
    if (!platz) {
      setQuittung(k ? `${k} gibt es noch nicht. Unter Plätze anlegen.` : `„${code}“ ist kein Fach-Etikett.`);
      return;
    }
    setPlatzId(platz.id);
    setQuittung(`Fach: ${platz.pfad}`);
    setScannerOffen(false);
    window.setTimeout(() => eingabe.current?.focus(), 50);
  }

  if (!daten && !fehler) return <div className="page loading">Werkstatt wird geladen</div>;

  return (
    <div className="page">
      <Kopf titel="Werkstatt" />
      {fehler && <LoadError was="Die Werkstatt" fehler={fehler} onRetry={laden} />}

      <form className="card" onSubmit={buchen}>
        <div className="inline-form-title">Einbuchen</div>
        <div className="form-group">
          <label className="form-label" htmlFor="werkstatt-fach">Fach</label>
          <div className="werkstatt-fachwahl">
            <select id="werkstatt-fach" className="form-select" value={platzId ?? ''}
              onChange={(e) => setPlatzId(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Noch ohne Fach</option>
              {ziele.map((p) => <option key={p.id} value={p.id}>{p.pfad} · {p.kennung}</option>)}
            </select>
            <button type="button" className="btn btn-secondary" onClick={() => setScannerOffen(true)}>
              Scannen
            </button>
          </div>
        </div>
        <div className="form-group">
          <label className="form-label" htmlFor="werkstatt-name">Was liegt dort? Enter bucht, dann die nächste Zeile</label>
          {/* Ein Textfeld statt einer Zeile, damit eingefuegte Listen ihre
              Zeilen behalten; Enter bucht, Umschalt+Enter macht eine neue Zeile. */}
          <textarea id="werkstatt-name" ref={eingabe} className="form-input werkstatt-eingabe" value={name}
            autoComplete="off" rows={Math.min(6, Math.max(1, name.split('\n').length))}
            placeholder="z. B. Schrauben M6" onChange={(e) => setName(e.target.value)}
            onKeyDown={(e: KeyboardEvent<HTMLTextAreaElement>) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                buchen();
              }
            }} />
        </div>
        {name.includes('\n') && (
          <div className="form-hinweis">{name.split('\n').filter((n) => n.trim()).length} Zeilen eingefügt, Enter bucht alle.</div>
        )}
        <button className="btn btn-primary btn-block" type="submit" disabled={!name.trim() || sendet}>
          {sendet ? 'Bucht …' : ziel ? `In ${ziel.name} buchen` : 'Ohne Fach buchen'}
        </button>
        {quittung && <div className="form-hinweis" role="status">{quittung}</div>}
      </form>

      {daten && daten.anzahl === 0 ? (
        <div className="empty-state">
          <div className="empty-state-icon"><Icon name="kiste" /></div>
          <div className="empty-state-text">Noch nichts erfasst.</div>
        </div>
      ) : daten?.faecher.map((f) => (
        <div key={f.platz_id ?? 'ohne'} className="expiry-group werkstatt-fach">
          <div className="expiry-group-header">
            {f.platz_id ? <Link to={`/plaetze/${f.platz_id}`}>{f.pfad}</Link> : 'Noch ohne Fach'}
            <span className="gruppe-nachsatz">{f.platz_id ? f.kennung : `${f.dinge.length} zum Einlagern`}</span>
          </div>
          {f.dinge.map((d) => (
            <DingZeile key={d.id} ding={d} ziele={ziele} offen={offen === d.id}
              onOeffnen={() => setOffen(offen === d.id ? null : d.id)}
              onFertig={() => { setOffen(null); laden(); }} onFehler={setFehler} />
          ))}
        </div>
      ))}

      <Link to="/plaetze" className="bereich-nebenweg">
        <Icon name="lupe" className="knopf-icon" />
        Wo ist …? Suche über alles unter Plätze
      </Link>

      <Scanner offen={scannerOffen} titel="Fach scannen" stand={ziel ? <>Jetzt: {ziel.pfad}</> : undefined}
        onCode={gescannt} onSchliessen={() => setScannerOffen(false)}>
        {quittung && <div className="form-hinweis">{quittung}</div>}
      </Scanner>
    </div>
  );
}

function DingZeile({ ding, ziele, offen, onOeffnen, onFertig, onFehler }: {
  ding: Ding;
  ziele: PlatzOut[];
  offen: boolean;
  onOeffnen: () => void;
  onFertig: () => void;
  onFehler: (t: string) => void;
}) {
  const [name, setName] = useState(ding.name);
  const [platz, setPlatz] = useState<number | null>(ding.platz_id ?? null);

  async function speichern(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.put(`/werkstatt/${ding.id}`, { name: name.trim(), platz_id: platz });
      onFertig();
    } catch (err) {
      onFehler(fehlertext(err));
    }
  }

  async function loeschen() {
    try {
      await api.del(`/werkstatt/${ding.id}`);
      rueckgaengigAnbieten(`„${ding.name}“ gelöscht`, 'sache', ding.id);
      onFertig();
    } catch (err) {
      onFehler(fehlertext(err));
    }
  }

  return (
    <div className="werkstatt-zeile">
      <button type="button" className="werkstatt-ding" onClick={onOeffnen} aria-expanded={offen}>
        <span className="expiry-item-name">{ding.name}</span>
      </button>
      {offen && (
        <form className="werkstatt-bearbeiten" onSubmit={speichern}>
          <input className="form-input" aria-label="Name" value={name} onChange={(e) => setName(e.target.value)} />
          <select className="form-select" aria-label="Fach" value={platz ?? ''}
            onChange={(e) => setPlatz(e.target.value ? Number(e.target.value) : null)}>
            <option value="">Noch ohne Fach</option>
            {ziele.map((p) => <option key={p.id} value={p.id}>{p.pfad} · {p.kennung}</option>)}
          </select>
          <div className="werkstatt-knoepfe">
            <button type="submit" className="btn btn-sm btn-primary" disabled={!name.trim()}>Speichern</button>
            <button type="button" className="btn btn-sm btn-secondary" onClick={loeschen}>Löschen</button>
          </div>
        </form>
      )}
    </div>
  );
}
