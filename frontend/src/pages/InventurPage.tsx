import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api, fehlertext } from '../api';
import type { InventurOut, PlatzDingOut, PlatzInhaltOut, PlatzOut } from '../types';
import Scanner from '../components/Scanner';
import LoadError from '../components/LoadError';
import { eingabe, je, soll, verteile, type PackPosten } from '../packungen';

type Fach = {
  platz: PlatzOut;
  dinge: PlatzDingOut[];
  dabei: boolean;
  gesehen: Set<string>;  // Kennungen der abgehakten Sachen
  codes: string[];       // gescannte Codes, auch fremde
  mengen: Record<number, string>;
  packungen: Record<string, number>;  // gescannte Packungen je Strichcode
  vonHand: Set<number>;               // Posten, deren Menge eingetippt wurde
};

// Ein Fach unter dem Gang zaehlt erst mit, wenn man es anfasst (Etikett,
// „Hier zählen“, Haken): ein vergessenes Fach meldete sonst alles als fehlend.
function fachAus(inhalt: PlatzInhaltOut, dabei = true): Fach {
  const mengen: Record<number, string> = {};
  inhalt.dinge.filter((x) => x.art === 'posten').forEach((x) => {
    // Vorbelegt mit dem gebuchten Stand, der Zaehler aendert nur, was abweicht.
    mengen[x.id] = x.menge != null ? eingabe(x.menge) : (x.detail ?? '').split(' ')[0].replace('.', ',');
  });
  return { platz: inhalt.platz, dinge: inhalt.dinge, dabei, gesehen: new Set(), codes: [], mengen,
           packungen: {}, vonHand: new Set() };
}

/** Der Platz und alles darunter, in Baumreihenfolge (Eltern vor Kindern). */
function baum(wurzel: PlatzOut, alle: PlatzOut[]): PlatzOut[] {
  const kinder = new Map<number, PlatzOut[]>();
  alle.forEach((p) => {
    if (p.eltern_id != null) kinder.set(p.eltern_id, [...(kinder.get(p.eltern_id) ?? []), p]);
  });
  const aus: PlatzOut[] = [];
  const gehe = (p: PlatzOut) => {
    aus.push(p);
    (kinder.get(p.id) ?? []).sort((a, b) => a.kennung.localeCompare(b.kennung)).forEach(gehe);
  };
  gehe(wurzel);
  return aus;
}

export default function InventurPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [faecher, setFaecher] = useState<Fach[] | null>(null);
  const [aktiv, setAktiv] = useState(0);
  const [fehler, setFehler] = useState<string | null>(null);
  const [hinweis, setHinweis] = useState<string | null>(null);
  const [scannerOffen, setScannerOffen] = useState(false);
  const [sendet, setSendet] = useState(false);

  const laden = useCallback(async () => {
    setFehler(null);
    try {
      const wurzel = await api.get<PlatzInhaltOut>(`/plaetze/${id}`);
      if (wurzel.unterplaetze.length === 0) {
        setFaecher([fachAus(wurzel)]);
        return;
      }
      const alle = await api.get<PlatzOut[]>('/plaetze');
      const darunter = baum(wurzel.platz, alle).slice(1);
      const inhalte = await Promise.all(darunter.map((p) => api.get<PlatzInhaltOut>(`/plaetze/${p.id}`)));
      setFaecher([fachAus(wurzel), ...inhalte.map((x) => fachAus(x, false))]);
    } catch (err) {
      setFehler(fehlertext(err));
    }
  }, [id]);

  useEffect(() => { laden(); }, [laden]);

  function aendern(i: number, f: (fach: Fach) => Fach) {
    setFaecher((l) => l && l.map((x, j) => (j === i ? f(x) : x)));
  }

  function code(c: string) {
    const t = c.trim();
    if (!t || !faecher) return;
    const gross = t.toUpperCase();
    if (gross.startsWith('L-')) {
      const i = faecher.findIndex((f) => f.platz.kennung.toUpperCase() === gross);
      if (i < 0) {
        setHinweis(`${t} liegt nicht in diesem Gang.`);
      } else {
        setAktiv(i);
        aendern(i, (f) => ({ ...f, dabei: true }));
        setHinweis(`Jetzt: ${faecher[i].platz.kennung} ${faecher[i].platz.name}`);
      }
      return;
    }
    const hier = faecher[aktiv];
    if (hier.dinge.some((d) => d.art === 'posten' && d.barcode === t)) {
      const r = packungZaehlen(hier, t);
      aendern(aktiv, () => r.fach);
      setHinweis(r.hinweis);
      return;
    }
    const istSache = hier.dinge.some((d) => d.art === 'sache' && d.kennung?.toUpperCase() === gross);
    const woanders = istSache ? undefined : faecher.find((f) => f.dinge.some((d) => d.art === 'posten' && d.barcode === t));
    if (woanders) {
      const name = woanders.dinge.find((d) => d.art === 'posten' && d.barcode === t)!.name;
      setHinweis(`${name} liegt laut Lager in ${woanders.platz.kennung}, erst das Fach-Etikett scannen.`);
      return;
    }
    setHinweis(null);
    aendern(aktiv, (f) => {
      const sache = f.dinge.find((d) => d.art === 'sache' && d.kennung?.toUpperCase() === gross);
      const gesehen = sache?.kennung ? new Set(f.gesehen).add(sache.kennung) : f.gesehen;
      return { ...f, gesehen, codes: [...f.codes, t] };
    });
  }

  /** Eine Packung mehr fuer die Posten mit diesem Strichcode im Fach. */
  function packungZaehlen(f: Fach, code: string): { fach: Fach; hinweis: string } {
    const gleiche = f.dinge.filter((d) => d.art === 'posten' && d.barcode === code);
    const name = gleiche[0].name;
    const zaehlbar: PackPosten[] = gleiche.filter((d) => !f.vonHand.has(d.id)).map((d) => ({
      id: d.id, menge: d.menge ?? 0, einheit: d.einheit ?? '', packung: d.packung ?? null, mhd: d.mhd ?? null,
    })).filter((x) => je(x) != null);
    if (zaehlbar.length === 0) {
      const grund = gleiche.every((d) => f.vonHand.has(d.id)) ? 'schon eingetippt' : 'ohne Packungsgröße';
      return { fach: { ...f, dabei: true }, hinweis: `${name}: ${grund}, bitte die Menge eintippen.` };
    }
    const scans = (f.packungen[code] ?? 0) + 1;
    const mengen = { ...f.mengen };
    verteile(zaehlbar, scans).forEach((m, id) => { mengen[id] = eingabe(m); });
    const sollGesamt = zaehlbar.reduce((n, x) => n + soll(x), 0);
    return {
      fach: { ...f, dabei: true, mengen, packungen: { ...f.packungen, [code]: scans } },
      hinweis: `${name}: ${scans}. Packung (laut Lager ${sollGesamt})`,
    };
  }

  async function vergleichen() {
    if (!faecher) return;
    setSendet(true);
    setFehler(null);
    try {
      const liste = faecher.filter((f) => f.dabei).map((f) => ({
        platz_id: f.platz.id,
        stuecke: [...new Set([...f.codes, ...f.gesehen])],
        posten: Object.entries(f.mengen)
          .map(([pid, text]) => ({ id: Number(pid), menge: Number(text.replace(',', '.')) }))
          .filter((p) => Number.isFinite(p.menge) && p.menge >= 0),
      }));
      if (liste.length === 0) {
        setFehler('Kein Fach gewählt.');
        return;
      }
      const wurzel = faecher[0].platz;
      const body = faecher.length === 1
        ? { platz_id: wurzel.id, stuecke: liste[0].stuecke, posten: liste[0].posten }
        : { platz_id: wurzel.id, faecher: liste };
      const inv = await api.post<InventurOut>('/inventur', body);
      navigate(`/inventur?neu=${inv.id}`);
    } catch (err) {
      setFehler(fehlertext(err));
    } finally {
      setSendet(false);
    }
  }

  if (fehler && !faecher) return <div className="page"><LoadError was="Der Platz" fehler={fehler} onRetry={laden} /></div>;
  if (!faecher) return <div className="page loading">Platz wird geladen</div>;

  const wurzel = faecher[0].platz;
  const gang = faecher.length > 1;
  const imGang = faecher.filter((f) => f.dabei);
  const sachenGesamt = imGang.reduce((n, f) => n + f.dinge.filter((d) => d.art === 'sache').length, 0);
  const gesehenGesamt = imGang.reduce((n, f) => n + f.gesehen.size, 0);
  const jetzt = faecher[aktiv];

  return (
    <div className="page">
      <Link to={`/plaetze/${wurzel.id}`} className="page-bereich">
        {wurzel.kennung} {wurzel.name}
      </Link>
      <h1 className="page-title">Inventur</h1>
      <p className="seiten-satz">
        Was wirklich da ist, abhaken oder scannen; bei Vorrat die gezählte Menge eintragen
        oder den Strichcode jeder Packung scannen.
        {gang && ' Ein gescanntes Fach-Etikett wechselt das Fach. Ein Fach zählt erst mit, wenn es angehakt ist.'}
        {' '}Gebucht wird nichts, Abweichungen kommen auf die Bestätigungsliste.
      </p>

      {fehler && <div className="error">{fehler}</div>}

      {faecher.map((f, i) => (
        <FachAbschnitt
          key={f.platz.id}
          fach={f}
          gang={gang}
          aktiv={gang && i === aktiv}
          onAktiv={() => setAktiv(i)}
          onAendern={(neu) => aendern(i, () => neu)}
        />
      ))}

      <div className="inventur-knoepfe">
        <button type="button" className="btn btn-secondary" onClick={() => setScannerOffen(true)}>Scannen</button>
        <button type="button" className="btn btn-primary" disabled={sendet} onClick={vergleichen}>
          {sendet ? 'Vergleicht …' : gang ? `Vergleichen (${imGang.length} Fächer)` : 'Vergleichen'}
        </button>
      </div>

      <Scanner
        offen={scannerOffen}
        titel="Inventur"
        stand={<>{jetzt.platz.kennung} {jetzt.platz.pfad} · {gesehenGesamt} von {sachenGesamt} gesehen</>}
        onCode={code}
        onSchliessen={() => setScannerOffen(false)}
      >
        {hinweis && <div className="form-hinweis">{hinweis}</div>}
        {!hinweis && jetzt.codes.length > 0 && <div className="form-hinweis">Zuletzt: {jetzt.codes[jetzt.codes.length - 1]}</div>}
      </Scanner>
    </div>
  );
}

function FachAbschnitt({ fach, gang, aktiv, onAktiv, onAendern }: {
  fach: Fach;
  gang: boolean;
  aktiv: boolean;
  onAktiv: () => void;
  onAendern: (neu: Fach) => void;
}) {
  const sachen = fach.dinge.filter((d) => d.art === 'sache');
  const posten = fach.dinge.filter((d) => d.art === 'posten');
  const fremd = fach.codes.filter((c) => !sachen.some((s) => s.kennung?.toUpperCase() === c.toUpperCase()));

  function umschalten(kennung: string) {
    const n = new Set(fach.gesehen);
    if (n.has(kennung)) n.delete(kennung); else n.add(kennung);
    onAendern({ ...fach, gesehen: n });
  }

  return (
    <section className={`inventur-fach${aktiv ? ' aktiv' : ''}${fach.dabei ? '' : ' aus'}`}>
      {gang && (
        <div className="inventur-fach-kopf">
          <label className="inventur-fach-wahl">
            <input type="checkbox" checked={fach.dabei} onChange={(e) => onAendern({ ...fach, dabei: e.target.checked })} />
            <span className="platz-kennung">{fach.platz.kennung}</span> {fach.platz.name}
          </label>
          {!aktiv && (
            <button type="button" className="sache-griff" onClick={() => { onAendern({ ...fach, dabei: true }); onAktiv(); }}>
              Hier zählen
            </button>
          )}
          {aktiv && <span className="inventur-fach-marke">scannt hier</span>}
          {!fach.dabei && <span className="sache-teil">nicht gezählt</span>}
        </div>
      )}
      {fach.dabei && (
        <>
          <div className="expiry-group">
            <div className="expiry-group-header">Stücke ({fach.gesehen.size} von {sachen.length} gesehen)</div>
            {sachen.length === 0 && <div className="gruppe-leer">Hier sind keine Stücke gebucht.</div>}
            {sachen.map((s) => (
              <label key={s.id} className="expiry-item inventur-zeile">
                <input
                  type="checkbox"
                  checked={!!s.kennung && fach.gesehen.has(s.kennung)}
                  onChange={() => s.kennung && umschalten(s.kennung)}
                />
                <div className="expiry-item-info">
                  <span className="expiry-item-name">
                    {s.kennung && <span className="platz-kennung">{s.kennung}</span>} {s.name}
                  </span>
                  <span className="expiry-item-detail">
                    {[s.detail, s.verbleib === 'vermisst' ? 'gilt als vermisst' : null].filter(Boolean).join(' · ')}
                  </span>
                </div>
              </label>
            ))}
          </div>

          {(posten.length > 0 || !gang) && (
            <div className="expiry-group">
              <div className="expiry-group-header">Vorrat ({posten.length})</div>
              {posten.length === 0 && <div className="gruppe-leer">Hier liegt kein Vorrat.</div>}
              {posten.map((p) => (
                <div key={p.id} className="expiry-item inventur-zeile">
                  <div className="expiry-item-info">
                    <span className="expiry-item-name">{p.name}</span>
                    <span className="expiry-item-detail">gebucht: {p.detail}</span>
                    {p.barcode && fach.packungen[p.barcode] != null && (
                      <span className="expiry-item-detail inventur-packungen">
                        {fach.packungen[p.barcode]} {fach.packungen[p.barcode] === 1 ? 'Packung' : 'Packungen'} gescannt
                      </span>
                    )}
                  </div>
                  <input
                    className="form-input inventur-menge"
                    inputMode="decimal"
                    aria-label={`Gezählte Menge ${p.name}`}
                    value={fach.mengen[p.id] ?? ''}
                    onChange={(e) => onAendern({
                      ...fach,
                      mengen: { ...fach.mengen, [p.id]: e.target.value },
                      vonHand: new Set(fach.vonHand).add(p.id),
                    })}
                  />
                </div>
              ))}
            </div>
          )}

          {fremd.length > 0 && (
            <div className="expiry-group">
              <div className="expiry-group-header">Gescannt, gehört nicht hierher ({fremd.length})</div>
              {fremd.map((c, i) => <div key={`${c}-${i}`} className="expiry-item"><span className="expiry-item-name">{c}</span></div>)}
            </div>
          )}
        </>
      )}
    </section>
  );
}
