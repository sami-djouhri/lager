import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, fehlertext } from '../api';

export interface PapierkorbEintrag {
  id: number;
  art: 'produkt' | 'posten' | 'sache' | 'platz';
  alte_id: string;
  titel: string;
  geloescht_am: string;
  endgueltig_am: string;
}

interface Angebot {
  text: string;
  art: PapierkorbEintrag['art'];
  alteId: number;
}

const EREIGNIS = 'lager:geloescht';
/** Wird nach jedem Zurückholen gesendet; Seiten laden darauf neu. */
export const ZURUECKGEHOLT = 'lager:zurueckgeholt';

export function rueckgaengigAnbieten(text: string, art: Angebot['art'], alteId: number): void {
  window.dispatchEvent(new CustomEvent<Angebot>(EREIGNIS, { detail: { text, art, alteId } }));
}

export async function zurueckholen(eintragId: number, art: string): Promise<{ art: string; id: number }> {
  const erg = await api.post<{ art: string; id: number }>(`/papierkorb/${eintragId}/wiederherstellen`);
  window.dispatchEvent(new CustomEvent(ZURUECKGEHOLT, { detail: { art, id: erg.id } }));
  return erg;
}

export default function RueckgaengigLeiste() {
  const [angebot, setAngebot] = useState<Angebot | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);
  const uhr = useRef<number>();
  const navigate = useNavigate();

  useEffect(() => {
    const neu = (e: Event) => {
      setFehler(null);
      setAngebot((e as CustomEvent<Angebot>).detail);
      window.clearTimeout(uhr.current);
      uhr.current = window.setTimeout(() => setAngebot(null), 8000);
    };
    window.addEventListener(EREIGNIS, neu);
    return () => window.removeEventListener(EREIGNIS, neu);
  }, []);

  if (!angebot) return null;

  async function zurueck() {
    if (!angebot) return;
    window.clearTimeout(uhr.current);
    try {
      const korb = await api.get<PapierkorbEintrag[]>('/papierkorb');
      const eintrag = korb.find((k) => k.art === angebot.art && k.alte_id === String(angebot.alteId));
      if (!eintrag) throw new Error('nicht mehr im Papierkorb');
      const erg = await zurueckholen(eintrag.id, angebot.art);
      setAngebot(null);
      if (angebot.art === 'platz') navigate(`/plaetze/${erg.id}`);
    } catch (err) {
      setFehler(fehlertext(err));
    }
  }

  return (
    <div className="toast rueckgaengig" role="status">
      <span>{fehler ? `Rückgängig ging nicht: ${fehler}` : angebot.text}</span>
      <button type="button" className="rueckgaengig-knopf" onClick={zurueck}>
        {fehler ? 'Erneut versuchen' : 'Rückgängig'}
      </button>
    </div>
  );
}
