import { useEffect, useState } from 'react';
import { api, fehlertext } from '../api';
import type { ElectronicAssetOut } from '../types';
import { bildUrl, fotoAuswaehlen, fotoSenden } from '../fotos';
import { EINBAENDE } from '../plaetze';

// `id` leer, `tt` gesetzt: ein Werk aus dem Werk-Vault, noch nicht im Katalog.
type Treffer = { id: number | null; tt?: string | null; titel: string; jahr?: string | null };

function zahlOderNull(text: string): number | null {
  const t = text.trim().replace(',', '.');
  if (!t) return null;
  const n = Number(t);
  return Number.isFinite(n) && n >= 0 ? n : NaN;
}

function zahlText(n: number | null | undefined): string {
  return n == null ? '' : String(n).replace('.', ',');
}

export default function StueckAngaben({ a, exemplar, kategorien = [], onNeu, onFertig }: {
  a: ElectronicAssetOut;
  exemplar: boolean;
  /** Vorschlaege fuer die Kategorie aus `/api/bereiche`; frei bleibt sie trotzdem. */
  kategorien?: string[];
  onNeu: (neu: ElectronicAssetOut) => void;
  onFertig: () => void;
}) {
  const [name, setName] = useState(a.name);
  const [treffer, setTreffer] = useState<Treffer[]>([]);
  const [discs, setDiscs] = useState<number | null>(a.discs ?? null);
  const [fehlen, setFehlen] = useState<number[]>(a.discs_fehlen ?? []);
  const [laeuft, setLaeuft] = useState<string | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);
  const [kategorie, setKategorie] = useState(a.category ?? '');
  const [kaufpreis, setKaufpreis] = useState(zahlText(a.purchase_price));
  const [kaufdatum, setKaufdatum] = useState(a.purchase_date ?? '');
  const [schaetzwert, setSchaetzwert] = useState(zahlText(a.estimated_resale_value));
  const [garantie, setGarantie] = useState(a.warranty_end ?? '');
  const [einband, setEinband] = useState(a.einband ?? '');
  const buch = exemplar && a.medium === 'Buch';

  useEffect(() => {
    const q = name.trim();
    if (!exemplar || q.length < 2 || q === a.name) {
      setTreffer([]);
      return;
    }
    const uhr = window.setTimeout(() => {
      api.get<Treffer[]>(`/medien/titel?q=${encodeURIComponent(q)}&werke=1`)
        .then((t) => setTreffer(t.filter((x) => x.id == null || x.id !== a.titel_id).slice(0, 8)))
        .catch(() => setTreffer([]));
    }, 250);
    return () => window.clearTimeout(uhr);
  }, [name, exemplar, a.name, a.titel_id]);

  async function machen(schritt: string, f: () => Promise<ElectronicAssetOut | void>) {
    setLaeuft(schritt);
    setFehler(null);
    try {
      const neu = await f();
      if (neu) onNeu(neu);
    } catch (err) {
      const text = fehlertext(err);
      if (text !== 'Kein Bild gewählt') setFehler(text);
    } finally {
      setLaeuft(null);
    }
  }

  const titelNeu = (t?: Treffer) => machen('titel', async () => {
    const neu = await api.post<ElectronicAssetOut>(`/electronics/${a.id}/titel`,
      t ? (t.id == null ? { tt: t.tt, name: t.titel } : { titel_id: t.id, name: t.titel }) : { name: name.trim() });
    setName(neu.name);
    setTreffer([]);
    return neu;
  });

  const wert = {
    category: kategorie.trim() || null,
    purchase_price: zahlOderNull(kaufpreis),
    purchase_date: kaufdatum || null,
    estimated_resale_value: zahlOderNull(schaetzwert),
    warranty_end: garantie || null,
  };
  const wertUngueltig = Number.isNaN(wert.purchase_price) || Number.isNaN(wert.estimated_resale_value);
  const wertGeaendert = wert.category !== (a.category ?? null)
    || wert.purchase_price !== (a.purchase_price ?? null)
    || wert.purchase_date !== (a.purchase_date ?? null)
    || wert.estimated_resale_value !== (a.estimated_resale_value ?? null)
    || wert.warranty_end !== (a.warranty_end ?? null);

  const discsGeaendert = discs !== (a.discs ?? null)
    || [...fehlen].sort().join() !== [...(a.discs_fehlen ?? [])].sort().join();

  return (
    <div className="inline-form stueck-angaben">
      <div className="inline-form-title">{a.kennung} Angaben &amp; Bilder</div>

      <div className="form-group">
        <label className="form-label">{exemplar ? 'Titel' : 'Name'}</label>
        <input className="form-input" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
        {treffer.length > 0 && (
          <div className="laden-wahl" role="group" aria-label="Aus dem Katalog">
            {treffer.map((t) => (
              <button key={t.id ?? t.tt ?? t.titel} type="button" className="laden-knopf sonstiger" disabled={laeuft != null}
                onClick={() => titelNeu(t)}>
                {t.titel}{t.jahr ? ` (${t.jahr})` : ''}{t.id == null ? ' · neu' : ''}
              </button>
            ))}
          </div>
        )}
        {exemplar && name.trim() !== a.name && treffer.length === 0 && name.trim().length >= 2 && (
          <p className="form-hinweis">Weder Katalogtitel noch Werk dazu. Anders schreiben oder mit Jahr suchen: ein neuer Film braucht ein Werk mit IMDb-Kennung.</p>
        )}
        <div className="inline-form-actions">
          <button className="btn btn-sm btn-primary" disabled={laeuft != null || !name.trim() || name.trim() === a.name}
            onClick={() => titelNeu()}>{laeuft === 'titel' ? '…' : 'Übernehmen'}</button>
        </div>
      </div>

      {buch && (
        <div className="form-group">
          <label className="form-label">Einband</label>
          <select className="form-select" value={einband} onChange={(e) => setEinband(e.target.value)}>
            <option value="">unbekannt</option>
            {/* Ein Altwert ausserhalb der Liste bleibt waehlbar, statt still zu verschwinden. */}
            {[...EINBAENDE, ...(a.einband && !EINBAENDE.includes(a.einband) ? [a.einband] : [])]
              .map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
          <div className="inline-form-actions">
            <button className="btn btn-sm btn-primary" disabled={laeuft != null || einband === (a.einband ?? '')}
              onClick={() => machen('einband', () => api.put<ElectronicAssetOut>(`/electronics/${a.id}`,
                { einband: einband || null }))}>
              {laeuft === 'einband' ? '…' : 'Einband speichern'}
            </button>
          </div>
        </div>
      )}

      {exemplar && !buch && (
        <div className="form-group">
          <label className="form-label">Discs</label>
          <div className="stueck-discs">
            <input className="form-input" type="number" min={1} max={99} inputMode="numeric"
              value={discs ?? ''} placeholder="?"
              onChange={(e) => {
                const n = e.target.value === '' ? null : Math.max(1, Math.min(99, Number(e.target.value)));
                setDiscs(n);
                setFehlen((f) => f.filter((x) => n != null && x <= n));
              }} />
            {discs != null && discs > 1 && Array.from({ length: discs }, (_, i) => i + 1).map((n) => (
              <label key={n} className="stueck-disc">
                <input type="checkbox" checked={!fehlen.includes(n)}
                  onChange={(e) => setFehlen((f) => (e.target.checked ? f.filter((x) => x !== n) : [...f, n]))} />
                Disc {n} da
              </label>
            ))}
          </div>
          <div className="inline-form-actions">
            <button className="btn btn-sm btn-primary" disabled={laeuft != null || !discsGeaendert}
              onClick={() => machen('discs', () => api.put<ElectronicAssetOut>(`/electronics/${a.id}`,
                { discs, discs_fehlen: discs == null ? [] : fehlen }))}>
              {laeuft === 'discs' ? '…' : 'Discs speichern'}
            </button>
          </div>
        </div>
      )}

      {!exemplar && (
        <div className="form-group">
          <label className="form-label">Wert</label>
          <div className="stueck-wert">
            <label>Kategorie
              <input className="form-input" list={`kategorien-${a.id}`} value={kategorie} maxLength={100}
                onChange={(e) => setKategorie(e.target.value)} />
            </label>
            <datalist id={`kategorien-${a.id}`}>
              {kategorien.map((k) => <option key={k} value={k} />)}
            </datalist>
            <label>Kaufpreis €
              <input className="form-input" inputMode="decimal" value={kaufpreis}
                onChange={(e) => setKaufpreis(e.target.value)} />
            </label>
            <label>Gekauft am
              <input className="form-input" type="date" value={kaufdatum} onChange={(e) => setKaufdatum(e.target.value)} />
            </label>
            <label>Geschätzter Wert €
              <input className="form-input" inputMode="decimal" value={schaetzwert}
                onChange={(e) => setSchaetzwert(e.target.value)} />
            </label>
            <label>Garantie bis
              <input className="form-input" type="date" value={garantie} onChange={(e) => setGarantie(e.target.value)} />
            </label>
          </div>
          <p className="form-hinweis">
            Der geschätzte Wert zählt für die Summe, wenn marktdienst nichts gefunden hat.
            Verkaufen schlägt das Lager nur Elektronik mit einem Marktwert von marktdienst vor.
          </p>
          {wertUngueltig && <p className="error">Preis und Wert als Zahl ab 0, leer heißt unbekannt.</p>}
          <div className="inline-form-actions">
            <button className="btn btn-sm btn-primary" disabled={laeuft != null || !wertGeaendert || wertUngueltig}
              onClick={() => machen('wert', () => api.put<ElectronicAssetOut>(`/electronics/${a.id}`, wert))}>
              {laeuft === 'wert' ? '…' : 'Wert speichern'}
            </button>
          </div>
        </div>
      )}

      <div className="form-group">
        <label className="form-label">Bilder</label>
        <div className="stueck-bilder">
          {(a.bilder ?? []).map((b) => (
            <div key={b.platz} className="stueck-bild">
              {b.datei
                ? <img src={bildUrl(a.id, b.platz, b.datei)} alt={b.name} loading="lazy" />
                : <div className="stueck-bild-leer" aria-hidden="true" />}
              <span className="stueck-bild-name">{b.name}{b.platz === 'vorne' ? ' (Vorschau)' : ''}</span>
              <button type="button" className="sache-griff" disabled={laeuft != null}
                onClick={() => machen(b.platz, async () => fotoSenden(a.id, await fotoAuswaehlen(), b.platz))}>
                {laeuft === b.platz ? '…' : b.datei ? 'Neu fotografieren' : 'Fotografieren'}
              </button>
              {b.datei && (
                <button type="button" className="sache-griff" disabled={laeuft != null}
                  onClick={() => machen(b.platz, async () => {
                    await api.del(`/sachen/${a.id}/foto?platz=${encodeURIComponent(b.platz)}`);
                    return api.get<ElectronicAssetOut>(`/electronics/${a.id}`);
                  })}>Entfernen</button>
              )}
            </div>
          ))}
        </div>
      </div>

      {fehler && <p className="error">{fehler}</p>}
      <div className="inline-form-actions">
        <button className="btn btn-sm btn-secondary" onClick={onFertig}>Fertig</button>
      </div>
    </div>
  );
}
