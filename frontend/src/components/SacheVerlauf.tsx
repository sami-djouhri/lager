import { useEffect, useState } from 'react';
import { api, fehlertext } from '../api';
import type { VerlaufEintragOut } from '../types';

function zeit(iso: string): string {
  const d = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`);
  return d.toLocaleString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export default function SacheVerlauf({ id }: { id: number }) {
  const [liste, setListe] = useState<VerlaufEintragOut[] | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);

  useEffect(() => {
    api.get<VerlaufEintragOut[]>(`/electronics/${id}/verlauf`).then(setListe).catch((e) => setFehler(fehlertext(e)));
  }, [id]);

  if (fehler) return <p className="error">{fehler}</p>;
  if (!liste) return <p className="lade-hinweis" role="status">Verlauf wird geladen</p>;
  if (liste.length === 0) return <p className="form-hinweis">Noch nichts aufgezeichnet.</p>;
  return (
    <ol className="sache-verlauf">
      {liste.map((e, i) => (
        <li key={i}>
          <span className="sache-verlauf-zeit">{zeit(e.am)}</span>
          <span><strong>{e.was}</strong>{' '}
            {e.alt != null && e.neu != null ? `${e.alt} → ${e.neu}` : e.neu ?? (e.alt != null ? `${e.alt} → leer` : '')}
          </span>
        </li>
      ))}
    </ol>
  );
}
