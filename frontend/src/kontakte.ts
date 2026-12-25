import { useEffect, useState } from 'react';

export const KONTAKTE_WEB = 'https://kontakte.home.arpa';

export interface Wahl {
  id: string;
  name: string | null;
}

export type KontakteStand =
  | { art: 'laedt' }
  | { art: 'da'; kontakte: Wahl[] }
  | { art: 'anmelden'; adresse: string }
  // Kontakte schläft (Wecker) oder antwortet nicht: ein Besuch dort weckt die App.
  | { art: 'weg' };

/** Der Name zur Kennung, so weit der Browser ihn kennt. */
export function kontaktName(stand: KontakteStand, id: string | null | undefined): string {
  if (!id) return '';
  if (stand.art !== 'da') return 'Kontakt';
  const k = stand.kontakte.find((x) => x.id === id);
  if (!k) return 'Kontakt (gelöscht?)';
  return k.name ?? 'Kontakt (privat)';
}

export function kontaktAdresse(id: string): string {
  return `${KONTAKTE_WEB}/k/${encodeURIComponent(id)}`;
}

async function holen(): Promise<KontakteStand> {
  try {
    const r = await fetch(`${KONTAKTE_WEB}/kontaktwahl.json`, { credentials: 'include' });
    const daten = await r.json().catch(() => null);
    if (r.status === 401 && daten?.anmelden) return { art: 'anmelden', adresse: daten.anmelden };
    if (!r.ok || !Array.isArray(daten?.kontakte)) return { art: 'weg' };
    return { art: 'da', kontakte: daten.kontakte as Wahl[] };
  } catch {
    // CORS-loser Fehler: meist die Warteseite des Weckers, sonst Netz.
    return { art: 'weg' };
  }
}

/** Einmal je Seite laden, und nur, wenn etwas verliehen ist oder gleich wird. */
export function useKontakte(noetig: boolean): [KontakteStand, () => void] {
  const [stand, setStand] = useState<KontakteStand>({ art: 'laedt' });
  const [runde, setRunde] = useState(0);
  useEffect(() => {
    if (!noetig) return;
    let aktiv = true;
    setStand({ art: 'laedt' });
    holen().then((s) => {
      if (aktiv) setStand(s);
    });
    return () => {
      aktiv = false;
    };
  }, [noetig, runde]);
  return [stand, () => setRunde((n) => n + 1)];
}
