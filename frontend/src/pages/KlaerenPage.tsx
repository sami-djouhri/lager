import { useCallback, useEffect, useState } from 'react';
import { api, fehlertext } from '../api';
import { useBereiche } from '../bereich/kontext';
import { GRUND_NAMEN } from '../plaetze';
import type { ElectronicAssetOut, Page, SchrittOut } from '../types';
import LoadError from '../components/LoadError';
import { TitelSuche, type TitelTreffer } from './LaufPage';

type Antwort = Record<string, unknown>;

function feld(s: SchrittOut, name: string): string | null {
  const v = (s.anfrage as Record<string, unknown>)[name];
  return typeof v === 'string' && v ? v : null;
}

function titel(s: SchrittOut): string {
  return feld(s, 'titel') ?? feld(s, 'name') ?? feld(s, 'code') ?? 'ohne Strichcode';
}

const ARTEN: Record<string, string> = {
  einbuchen: 'Einbuchen', lagern: 'Lagern', abschluss: 'Abschluss', ausbuchen: 'Ausbuchen',
  verbrauchen: 'Verbrauchen', posten: 'Quittung korrigieren', sache: 'Angaben', abgang: 'Abgang',
  marktdienst: 'Verkaufen', titel: 'Titel ändern', foto: 'Foto', foto_weg: 'Foto entfernen',
  produkt_neu: 'Neues Produkt', produkt: 'Produkt ändern', produkt_weg: 'Produkt löschen',
};

/* Feldnamen der API, wie der Konflikt sie nennt. Unbekannte stehen roh da. */
const FELDER: Record<string, string> = {
  quantity: 'Menge', mhd: 'MHD', notes: 'Notiz', verbleib: 'Verbleib', discs: 'Discs',
  discs_fehlen: 'fehlende Discs', name: 'Name', marktdienst: 'Verkauf', min_stock: 'Mindestbestand',
  condition: 'Zustand', teil: 'Teil', edition: 'Edition', einband: 'Einband', medium: 'Medium',
  sell_decision: 'Entscheid', abgang: 'Abgang',
};

function wert(v: unknown): string {
  if (v === null || v === undefined || v === '') return 'leer';
  return Array.isArray(v) ? v.join(', ') || 'leer' : String(v);
}

function Karte({ s, istFilm, bereichName, antworten, verwerfen }: {
  s: SchrittOut;
  istFilm: boolean;
  bereichName: string | null;
  antworten: (felder: Antwort) => void;
  verwerfen: () => void;
}) {
  const a = (s.antwort ?? {}) as Record<string, any>;
  /* Wie in LaufPage: der Satz zum Strichcode nur, wenn einer gescannt wurde. */
  const unbekannt = a.hinweis ? `${a.hinweis} ` : feld(s, 'code') ? 'Diesen Strichcode kennt das Lager noch nicht. ' : '';
  const [name, setName] = useState<string>(feld(s, 'name') ?? a.vorschlag?.name ?? '');
  const [menge, setMenge] = useState('');
  const [einheit, setEinheit] = useState<string>(a.produkt_einheit ?? 'g');
  const art = ARTEN[s.art] ?? s.art;
  const wann = s.gescannt_am ? new Date(s.gescannt_am).toLocaleString('de-DE', { dateStyle: 'short', timeStyle: 'short' }) : null;

  let inhalt: JSX.Element | null = null;
  if (s.status === 'fehler') {
    inhalt = (<>
      <div className="lauf-meldung fehler">{s.meldung ?? 'Nicht gebucht.'}</div>
      <button type="button" className="btn btn-sm btn-secondary" onClick={verwerfen}>Erledigt</button>
    </>);
  } else if (s.status === 'wartet') {
    inhalt = (<>
      <p>{s.art === 'abschluss' ? 'Wartet, bis alle Scans dieses Laufs entschieden sind.'
        : 'Wartet, bis das Stück dazu gebucht ist (es steht selbst noch hier).'}</p>
      <button type="button" className="btn btn-sm btn-secondary" onClick={verwerfen}>{s.art === 'abschluss' ? 'Ohne Abschluss' : 'Verwerfen'}</button>
    </>);
  } else if (a.art === 'konflikt') {
    inhalt = (<>
      <p>Seit dem Scan hat sich das beim Dienst geändert:</p>
      <ul>{Object.entries(a.unterschiede ?? {}).map(([k, u]: [string, any]) => (
        <li key={k}>{u.name ? `${u.name}, ` : ''}{FELDER[k] ?? (/^\d+$/.test(k) ? 'Menge' : k)}: am Telefon {wert(u.vorher)}, jetzt {wert(u.jetzt)}</li>
      ))}</ul>
      <button type="button" className="btn btn-sm btn-secondary" onClick={() => antworten({ trotzdem: true })}>Trotzdem ausführen</button>
      <button type="button" className="btn btn-sm btn-secondary" onClick={verwerfen}>Verwerfen</button>
    </>);
  } else if (s.status === 'laeuft') {
    inhalt = <p>Wird gerade gebucht.</p>;
  } else if (a.art === 'name_fehlt' && istFilm) {
    inhalt = (<>
      <p>{unbekannt}Welcher Titel?</p>
      <TitelSuche text={name} onText={setName} onWahl={(t: TitelTreffer) => antworten({
        name: name.trim() || t.titel,
        ...(t.id != null ? { titel_id: t.id, katalogtitel: t.titel } : { tt: t.tt }),
      })} />
      <button type="button" className="btn btn-sm btn-secondary" onClick={verwerfen}>Nicht erfassen</button>
    </>);
  } else if (a.art === 'name_fehlt') {
    inhalt = (
      <form onSubmit={(e) => { e.preventDefault(); if (name.trim()) antworten({ name: name.trim() }); }}>
        <p>{unbekannt}{a.vorschlag ? `Vorschlag aus ${a.vorschlag.quelle}, bitte prüfen.` : 'Wie heißt es?'}</p>
        <input className="form-input" value={name} onChange={(e) => setName(e.target.value)} />
        <button type="submit" className="btn btn-sm btn-secondary" disabled={!name.trim()}>Einbuchen</button>
        <button type="button" className="btn btn-sm btn-secondary" onClick={verwerfen}>Verwerfen</button>
      </form>
    );
  } else if (a.art === 'menge_fehlt') {
    const zahl = Number(menge.replace(',', '.'));
    inhalt = (
      <form onSubmit={(e) => { e.preventDefault(); if (zahl > 0) antworten({ menge: zahl, einheit }); }}>
        <p>Wie viel {a.produkt_name}? Das Lager kennt dafür noch keine Packungsgröße.</p>
        <input className="form-input" inputMode="decimal" value={menge} onChange={(e) => setMenge(e.target.value)} />
        {['g', 'kg', 'ml', 'l', 'piece'].map((e) => (
          <button key={e} type="button" className={`chip${einheit === e ? ' active' : ''}`} onClick={() => setEinheit(e)}>
            {e === 'piece' ? 'Stück' : e}
          </button>
        ))}
        <button type="submit" className="btn btn-sm btn-secondary" disabled={!(zahl > 0)}>Einbuchen</button>
        <button type="button" className="btn btn-sm btn-secondary" onClick={verwerfen}>Verwerfen</button>
      </form>
    );
  } else if (a.art === 'bekannt') {
    inhalt = (<>
      <p>Davon gibt es schon {a.vorhanden?.length === 1 ? 'ein Stück' : `${a.vorhanden?.length} Stücke`}:</p>
      <ul>{(a.vorhanden ?? []).map((v: any) => <li key={v.id}>{v.kennung} {v.name} · {v.platz_pfad || 'nicht eingelagert'}</li>)}</ul>
      <button type="button" className="btn btn-sm btn-secondary" onClick={() => antworten({ bestaetigt: true })}>Neues Stück</button>
      <button type="button" className="btn btn-sm btn-secondary" onClick={verwerfen}>Ist dasselbe</button>
    </>);
  } else if (a.art === 'welches') {
    inhalt = (<>
      <p>{a.mhds?.length ? 'Welches MHD?' : 'Welcher Zustand?'}</p>
      {a.mhds?.length
        ? a.mhds.map((m: string | null) => (
          <button key={m ?? 'ohne'} type="button" className="chip" onClick={() => antworten(m ? { mhd: m } : { ohne_mhd: true })}>{m ?? 'ohne MHD'}</button>
        ))
        : (a.zustaende ?? []).map((z: string) => (
          <button key={z} type="button" className="chip" onClick={() => antworten({ zustand: z })}>{z}</button>
        ))}
      <button type="button" className="btn btn-sm btn-secondary" onClick={verwerfen}>Verwerfen</button>
    </>);
  } else if (a.art === 'grund_fehlt') {
    inhalt = (<>
      <p>Warum herausgenommen?</p>
      {(a.gruende ?? []).map((g: string) => (
        <button key={g} type="button" className="chip" onClick={() => antworten({ grund: g })}>{GRUND_NAMEN[g] ?? g}</button>
      ))}
      <button type="button" className="btn btn-sm btn-secondary" onClick={verwerfen}>Verwerfen</button>
    </>);
  }

  return (
    <li className="lauf-frage">
      <small>{art}{bereichName ? ` · ${bereichName}` : ''}{wann ? ` · ${wann}` : ''}</small>
      <strong>{titel(s)}</strong>
      {inhalt}
    </li>
  );
}

function istPlatzhalter(s: ElectronicAssetOut): boolean {
  return !!s.barcode && s.name === `Disc, Strichcode ${s.barcode}`;
}

function TitelFehlt({ s, fertig }: { s: ElectronicAssetOut; fertig: (text: string, fehler?: boolean) => void }) {
  const [text, setText] = useState(istPlatzhalter(s) ? '' : s.name);
  return (
    <li className="lauf-frage">
      <small>{s.kennung}{s.medium ? ` · ${s.medium}` : ''} · {s.platz_pfad || 'nicht eingelagert'}{s.barcode ? ` · ${s.barcode}` : ''}</small>
      <strong>{s.name}</strong>
      <TitelSuche text={text} onText={setText} onWahl={(t: TitelTreffer) => {
        api.post<ElectronicAssetOut>(`/electronics/${s.id}/titel`,
          t.id != null ? { name: t.titel, titel_id: t.id } : { name: t.titel, tt: t.tt })
          .then((neu) => fertig(`${s.kennung}: ${neu.name}`))
          .catch((e) => fertig(fehlertext(e), true));
      }} />
    </li>
  );
}

export default function KlaerenPage() {
  const { bereiche } = useBereiche();
  const [liste, setListe] = useState<SchrittOut[] | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);
  const [meldung, setMeldung] = useState<{ text: string; fehler?: boolean } | null>(null);

  const laden = useCallback(() => {
    api.get<SchrittOut[]>('/schritte')
      .then((l) => { setListe(l); setFehler(null); })
      .catch((e) => setFehler(fehlertext(e)));
  }, []);
  useEffect(laden, [laden]);

  const medien = bereiche.find((b) => b.bauart === 'exemplar' && b.bereit);
  const [ohneTitel, setOhneTitel] = useState<ElectronicAssetOut[]>([]);
  const ohneTitelLaden = useCallback(() => {
    if (!medien) return;
    api.get<Page<ElectronicAssetOut>>(`/electronics?bereich=${medien.schluessel}&titel_offen=true&limit=200`)
      .then((p) => setOhneTitel(p.items))
      .catch((e) => setFehler(fehlertext(e)));
  }, [medien?.schluessel]);
  useEffect(ohneTitelLaden, [ohneTitelLaden]);

  const tun = (weg: Promise<SchrittOut>, s: SchrittOut) => {
    weg.then((aus) => setMeldung({ text: aus.status === 'erledigt' ? `${titel(s)}: gebucht` : aus.status === 'verworfen' ? `${titel(s)}: nicht erfasst` : `${titel(s)}: ${aus.status}` }))
      .catch((e) => setMeldung({ text: fehlertext(e), fehler: true }))
      .finally(laden);
  };

  return (
    <div className="page">
      <h1 className="page-title">Klären</h1>
      <p>Buchungen aus der Lager-App, die eine Antwort brauchen. Dieselbe Liste steht in der App.</p>
      {fehler && <LoadError was="Die Liste" fehler={fehler} onRetry={laden} />}
      {meldung && <div className={`lauf-meldung${meldung.fehler ? ' fehler' : ''}`}>{meldung.text}</div>}
      {liste && liste.length === 0 && <p>Nichts zu klären.</p>}
      <ul className="klaeren-liste">
        {(liste ?? []).map((s) => {
          const b = bereiche.find((x) => x.schluessel === feld(s, 'bereich'));
          return (
            <Karte
              key={s.schluessel}
              s={s}
              istFilm={b?.bauart === 'exemplar'}
              bereichName={b?.name ?? null}
              antworten={(felder) => tun(api.post<SchrittOut>(`/schritte/${s.schluessel}/antwort`, { felder }), s)}
              verwerfen={() => tun(api.post<SchrittOut>(`/schritte/${s.schluessel}/verwerfen`), s)}
            />
          );
        })}
      </ul>
      {ohneTitel.length > 0 && (<>
        <h2 className="regal-titel">Titel fehlt</h2>
        <p>Sofort gebucht, als UPCitemdb gedrosselt war, oder kein eindeutiges Werk. Was der Dienst
          selbst erkennt, trägt er nach; hier wählst du den Rest.</p>
        <ul className="klaeren-liste">
          {ohneTitel.map((s) => (
            <TitelFehlt key={s.id} s={s} fertig={(text, f) => { setMeldung({ text, fehler: f }); ohneTitelLaden(); }} />
          ))}
        </ul>
      </>)}
    </div>
  );
}
