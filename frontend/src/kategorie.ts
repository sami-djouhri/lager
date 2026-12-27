export function kategorie(name: string): number {
  let h = 0;
  for (const z of name.trim().toLowerCase()) h = (Math.imul(h, 31) + (z.codePointAt(0) ?? 0)) >>> 0;
  return (h % 8) + 1;
}

/** CSS-Variable des Tons, fuer `style={{ '--kat': ... }}`. */
export function kategorieVar(name: string): string {
  return `var(--saganta-kat-${kategorie(name)})`;
}
