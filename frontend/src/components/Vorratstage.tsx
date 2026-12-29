import { useEffect, useState } from 'react';
import { api } from '../api';
import type { VorratstageOut } from '../types';
import { einheit, menge } from '../einheiten';

/* Vorratstage (VORRAT_KONZEPT.md, Z1, Entscheid C): wie lange der Kellerbestand
   reicht, als kleinster Wert mit seinem Artikel. Gerechnet wird am Dienst
   (app/services/vorratstage.py); ein Essential ohne genug Kellerentnahmen steht
   mit Namen da, nie mit einer geratenen Zahl. Ohne Essentials zeigt der Baustein
   nichts. Ein Ladefehler zeigt ebenfalls nichts: die Zeile ist eine Zugabe zur
   Statistik, die Reiter darunter melden ihre eigenen Fehler. */
export default function Vorratstage({ bereich }: { bereich: string }) {
  const [daten, setDaten] = useState<VorratstageOut | null>(null);

  useEffect(() => {
    let aktiv = true;
    setDaten(null);
    api.get<VorratstageOut>(`/stats/vorratstage?bereich=${encodeURIComponent(bereich)}`)
      .then((d) => { if (aktiv) setDaten(d); })
      .catch(() => { if (aktiv) setDaten(null); });
    return () => { aktiv = false; };
  }, [bereich]);

  if (!daten || (!daten.kleinster && daten.ohne_verlauf.length === 0)) return null;
  const k = daten.kleinster;
  const ohne = daten.ohne_verlauf.map((z) => z.product_name);
  return (
    <section className="card" aria-label="Vorratstage" data-testid="vorratstage">
      {k ? (
        <p>
          Der Keller reicht noch <strong>{k.vorratstage.toLocaleString('de-DE')} Tage</strong>,
          am kürzesten bei {k.product_name} ({menge(k.keller_bestand, k.unit)} im Keller,
          {' '}{k.tagesverbrauch.toLocaleString('de-DE')} {einheit(k.unit)} je Tag).
        </p>
      ) : (
        <p>Vorratstage: noch keine Zahl, es fehlen Kellerentnahmen.</p>
      )}
      {ohne.length > 0 && (
        <p className="hinweis">Noch ohne Verlauf: {ohne.join(', ')}</p>
      )}
    </section>
  );
}
