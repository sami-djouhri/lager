import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, fehlertext } from '../api';
import type { AuswahlEinlagernOut, ElectronicAssetOut, LagernOut, PlatzDingOut, PlatzOut, ShopfloorOut } from '../types';
import { useBereiche, weg } from '../bereich/kontext';
import LoadError from '../components/LoadError';
import { dingFotoUrl } from '../fotos';
import { ladePlaetze } from '../plaetze';

const VERKAUFBAR = new Set(['technik', 'medien']);

const schluessel = (d: PlatzDingOut) => `${d.art}-${d.id}`;

export default function ShopfloorPage() {
  const { bereiche } = useBereiche();
  const [daten, setDaten] = useState<ShopfloorOut | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);
  const [laeuft, setLaeuft] = useState<number | null>(null);
  const [meldung, setMeldung] = useState<string | null>(null);
  const [auswahl, setAuswahl] = useState<Set<string> | null>(null);
  const [plaetze, setPlaetze] = useState<PlatzOut[]>([]);
  const [ziel, setZiel] = useState<number | null>(null);
  const [lagert, setLagert] = useState(false);
  const [zuletzt, setZuletzt] = useState<LagernOut[] | null>(null);

  const laden = useCallback(async () => {
    setFehler(null);
    try {
      setDaten(await api.get<ShopfloorOut>('/shopfloor'));
    } catch (err) {
      setFehler(fehlertext(err));
    }
  }, []);

  useEffect(() => {
    laden();
  }, [laden]);

  const imModus = auswahl !== null;
  useEffect(() => {
    if (imModus && plaetze.length === 0) ladePlaetze().then(setPlaetze).catch(() => setPlaetze([]));
  }, [imModus, plaetze.length]);

  const alleDinge = daten?.gruppen.flatMap((g) => g.dinge) ?? [];
  const offen = daten?.gruppen.find((g) => g.grund === null)?.dinge ?? [];

  function umschalten(d: PlatzDingOut) {
    setAuswahl((alt) => {
      const neu = new Set(alt ?? []);
      if (neu.has(schluessel(d))) neu.delete(schluessel(d));
      else neu.add(schluessel(d));
      return neu;
    });
    // Ein Ding, das schon ein Fach kennt („gehört nach"), schlägt es vor.
    if (ziel == null && d.platz_id != null) setZiel(d.platz_id);
  }

  async function einlagern() {
    if (!auswahl || ziel == null) return;
    const gewaehlt = alleDinge.filter((d) => auswahl.has(schluessel(d)));
    setLagert(true);
    setMeldung(null);
    try {
      const r = await api.post<AuswahlEinlagernOut>('/laeufe/lagern/auswahl', {
        platz_id: ziel,
        posten: gewaehlt.filter((d) => d.art === 'posten').map((d) => d.id),
        sachen: gewaehlt.filter((d) => d.art === 'sache').map((d) => d.id),
      });
      const n = r.gebucht.length;
      setMeldung(`${n} ${n === 1 ? 'Ding liegt' : 'Dinge liegen'} jetzt in ${r.platz.kennung} ${r.platz.pfad}.`);
      setZuletzt(r.gebucht);
      setAuswahl(null);
      await laden();
    } catch (err) {
      setMeldung(`${fehlertext(err)}. Die Liste ist neu geladen, bitte noch einmal wählen.`);
      setAuswahl(new Set());
      await laden();
    } finally {
      setLagert(false);
    }
  }

  async function rueckgaengig() {
    if (!zuletzt) return;
    setLagert(true);
    try {
      for (const z of zuletzt) {
        await api.post('/laeufe/lagern/zuruecknehmen', {
          ...(z.ding!.art === 'posten' ? { posten_id: z.ding!.id } : { sache_id: z.ding!.id }),
          vorher_platz_id: z.vorher_platz_id ?? null,
          vorher_verbleib: z.vorher_verbleib ?? null,
          vorher_grund: z.vorher_grund ?? null,
        });
      }
      setMeldung('Zurückgenommen, alles liegt wieder auf dem Shopfloor.');
      setZuletzt(null);
    } catch (err) {
      setMeldung(fehlertext(err));
    } finally {
      setLagert(false);
      await laden();
    }
  }

  async function verkaufen(id: number) {
    setLaeuft(id);
    setMeldung(null);
    try {
      const a = await api.post<ElectronicAssetOut>(`/electronics/${id}/verkaufen`);
      setMeldung(a.marktdienst ? `${a.name}: zum Verkauf, Marktdienst übernimmt.`
        : `${a.name}: Entscheid „verkaufen“ gesetzt (Marktdienst ist nicht angebunden).`);
      await laden();
    } catch (err) {
      setMeldung(fehlertext(err));
    } finally {
      setLaeuft(null);
    }
  }

  const bereichName = (s: string) => bereiche.find((b) => b.schluessel === s)?.name ?? s;

  return (
    <div className={`page${imModus ? ' page-mit-leiste' : ''}`}>
      <Link to="/plaetze" className="page-bereich">Plätze</Link>
      <h1 className="page-title">Shopfloor</h1>
      <p className="seiten-satz">
        Was eingebucht ist, zählt als vorhanden, auch ohne Platz. Einlagern hilft beim
        Wiederfinden: mehrere ankreuzen und in ein Fach legen, oder im{' '}
        <Link to="/lagern">Lagern-Lauf</Link> scannen.
      </p>

      {meldung && (
        <p className="seiten-satz" role="status">
          {meldung}
          {zuletzt && (
            <>
              {' '}<button type="button" className="sache-griff" onClick={rueckgaengig} disabled={lagert}>Rückgängig</button>
            </>
          )}
        </p>
      )}

      {daten && daten.anzahl > 0 && (
        <div className="auswahl-kopf">
          {imModus ? (
            <>
              {offen.length > 0 && (
                <button className="btn btn-sm btn-secondary"
                  onClick={() => setAuswahl(new Set([...(auswahl ?? []), ...offen.map(schluessel)]))}>
                  Alle noch nicht eingelagerten ({offen.length})
                </button>
              )}
              <button className="btn btn-sm btn-secondary" onClick={() => setAuswahl(new Set())} disabled={auswahl.size === 0}>
                Keine
              </button>
              <button className="btn btn-sm btn-secondary auswahl-ende" onClick={() => setAuswahl(null)}>
                Abbrechen
              </button>
            </>
          ) : (
            <button className="btn btn-sm btn-secondary" onClick={() => { setAuswahl(new Set()); setZuletzt(null); }}>
              Mehrere einlagern
            </button>
          )}
        </div>
      )}
      {fehler && <LoadError was="Der Shopfloor" fehler={fehler} onRetry={laden} />}
      {!daten && !fehler && <p className="lade-hinweis" role="status">Wird geladen</p>}

      {daten && daten.anzahl === 0 && (
        <div className="empty-state">
          <div className="empty-state-text">Alles ist an seinem Platz.</div>
        </div>
      )}

      {daten && daten.anzahl > 0 && (
        <div className="expiry-section">
          {daten.gruppen.filter((g) => g.dinge.length > 0).map((g) => (
            <div key={g.grund ?? 'ohne'} className="expiry-group">
              <div className="expiry-group-header">{g.name} ({g.dinge.length})</div>
              {g.dinge.map((d) => {
                if (imModus) {
                  const gewaehlt = auswahl.has(schluessel(d));
                  return (
                    <button key={schluessel(d)} type="button" aria-pressed={gewaehlt}
                      className={`expiry-item shopfloor-waehlbar${gewaehlt ? ' gewaehlt' : ''}`}
                      onClick={() => umschalten(d)}>
                      <input type="checkbox" className="stock-card-haken" checked={gewaehlt} readOnly tabIndex={-1} aria-hidden />
                      {dingFotoUrl(d) && <img className="produkt-daumen" src={dingFotoUrl(d)!} alt="" loading="lazy" />}
                      <div className="expiry-item-info">
                        <span className="expiry-item-name">{d.name}</span>
                        <span className="expiry-item-detail">
                          {[bereichName(d.bereich), d.detail, d.platz_pfad ? `gehört nach ${d.platz_pfad}` : '']
                            .filter(Boolean).join(' · ')}
                        </span>
                      </div>
                    </button>
                  );
                }
                const zeile = (
                <Link
                  key={`${d.art}-${d.id}`}
                  to={d.art === 'sache' ? weg(d.bereich) : weg(d.bereich, 'bestand')}
                  className="expiry-item"
                >
                  {dingFotoUrl(d) && <img className="produkt-daumen" src={dingFotoUrl(d)!} alt="" loading="lazy" />}
                  <div className="expiry-item-info">
                    <span className="expiry-item-name">{d.name}</span>
                    <span className="expiry-item-detail">
                      {[bereichName(d.bereich), d.detail, d.platz_pfad ? `gehört nach ${d.platz_pfad}` : '']
                        .filter(Boolean).join(' · ')}
                    </span>
                  </div>
                </Link>
                );
                if (g.grund !== null || d.art !== 'sache' || !VERKAUFBAR.has(d.bereich)) return zeile;
                return (
                  <div key={`${d.art}-${d.id}`} className="shopfloor-zeile">
                    {zeile}
                    <button type="button" className="sache-griff" disabled={laeuft === d.id}
                      onClick={() => verkaufen(d.id)}>
                      {laeuft === d.id ? '…' : 'Verkaufen'}
                    </button>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      )}

      {imModus && (
        <div className="auswahl-leiste" role="region" aria-label="Auswahl einlagern">
          <div className="auswahl-leiste-zeile">
            <span className="auswahl-zahl">
              {auswahl.size === 0 ? 'Nichts gewählt' : `${auswahl.size} gewählt`}
            </span>
            <select className="form-select shopfloor-fach" aria-label="Fach" value={ziel ?? ''}
              onChange={(e) => setZiel(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Fach wählen</option>
              {plaetze.map((p) => <option key={p.id} value={p.id}>{p.pfad} · {p.kennung}</option>)}
            </select>
          </div>
          <button type="button" className="btn btn-primary btn-block" onClick={einlagern}
            disabled={lagert || auswahl.size === 0 || ziel == null}>
            {lagert ? 'Wird eingelagert …' : 'In dieses Fach legen'}
          </button>
        </div>
      )}
    </div>
  );
}
