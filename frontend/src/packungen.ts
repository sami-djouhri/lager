/* Vorrat in der Inventur per Strichcode zaehlen: je Scan eine Packung, verteilt
   auf die Posten desselben Produkts im Fach. Gleiche Regel wie in der Lager-App
   seit 0.29.0 (feature-lager/.../domain/Packungen.kt); wer eine Seite aendert,
   aendert beide.

   Wer alle Packungen scannt, bekommt genau den Soll-Wert, keine Abweichung.
   Ein angebrochener Posten (350 g aus einer 500-g-Packung) ist eine Packung; wer
   ihn scannt, zaehlt ihn als vorhanden, nicht als 500 g. Erst eine fehlende oder
   eine zusaetzliche Packung aendert die Menge, und zwar um ganze Packungen. */

export type PackPosten = { id: number; menge: number; einheit: string; packung: number | null; mhd: string | null };

/** Die Menge fuers Eingabefeld, ungerundet (350,25 bleibt 350,25). */
export function eingabe(m: number): string {
  return Number.isInteger(m) ? String(m) : String(m).replace('.', ',');
}

/** Wie viel eine Packung in der Einheit des Postens ist; null = nur Eintippen. */
export function je(p: PackPosten): number | null {
  if (p.einheit === 'piece') return 1;
  if (p.packung != null && p.packung > 0) return p.packung;
  return null;
}

/** Wie viele Packungen der Posten laut Dienst sind (ein Rest zaehlt als eine). */
export function soll(p: PackPosten): number {
  const j = je(p);
  if (j == null) return 0;
  return Math.max(1, Math.ceil(p.menge / j - 1e-9));
}

/** Die gezaehlten Mengen nach `scans` Packungen. Zuerst die frueheste Frist,
    jeder Posten bis zu seinem Soll, der Rest kommt zum letzten. Posten ohne
    Packungsgroesse fehlen im Ergebnis. */
export function verteile(posten: PackPosten[], scans: number): Map<number, number> {
  const zaehlbar = posten.filter((p) => je(p) != null).sort((a, b) => {
    if ((a.mhd == null) !== (b.mhd == null)) return a.mhd == null ? 1 : -1;
    if (a.mhd !== b.mhd) return (a.mhd ?? '') < (b.mhd ?? '') ? -1 : 1;
    return a.id - b.id;
  });
  const aus = new Map<number, number>();
  let rest = scans;
  zaehlbar.forEach((p, i) => {
    const j = je(p)!;
    const s = soll(p);
    const hier = i === zaehlbar.length - 1 ? rest : Math.min(rest, s);
    rest -= hier;
    aus.set(p.id, hier === s ? p.menge : hier > s ? p.menge + (hier - s) * j : hier * j);
  });
  return aus;
}
