import type { Annuncio, Dataset } from "./types";

/**
 * Comune di ogni annuncio, per il menu in alto a destra (Verona, Villafranca, San Giovanni Lupatoto…).
 * Il bot lo pubblica nella colonna "comune"; nei dati pubblicati prima si ricava dalla microzona
 * (ogni microzona sa di che comune è). Senza nessuno dei due è il comune principale del territorio.
 */
export interface ConteggioComune { nome: string; attivi: number }

export function comuneZone(d: Dataset): Map<string, string> {
  const m = new Map<string, string>();
  for (const z of d.zone) {
    const c = z.props?.comune;
    if (typeof c === "string" && c) m.set(z.nome, c);
  }
  return m;
}

export function comuneDi(a: Annuncio, zone: Map<string, string>, principale: string): string {
  return a.comune || (a.microzona && zone.get(a.microzona)) || principale;
}

export function conteggioComuni(d: Dataset): ConteggioComune[] {
  const zone = comuneZone(d);
  const n = new Map<string, number>();
  for (const a of d.annunci) {
    if (!a.attivo) continue;
    const c = comuneDi(a, zone, d.territorio);
    n.set(c, (n.get(c) ?? 0) + 1);
  }
  // anche i comuni con solo aste o negozi attivi
  for (const a of [...d.aste, ...(d.commerciali ?? [])]) {
    const c = comuneDi(a, zone, d.territorio);
    if (!n.has(c)) n.set(c, 0);
  }
  return [...n.entries()]
    .map(([nome, attivi]) => ({ nome, attivi }))
    .sort((a, b) => Number(b.nome === d.territorio) - Number(a.nome === d.territorio) || a.nome.localeCompare(b.nome, "it"));
}

/** Lo stesso dataset con solo gli annunci, le aste, le microzone e le mediane di un comune. */
export function filtraPerComune(d: Dataset, comune: string): Dataset {
  const zone = comuneZone(d);
  const di = (a: Annuncio) => comuneDi(a, zone, d.territorio) === comune;
  const annunci = d.annunci.filter(di);
  const uids = new Set(annunci.map((a) => a.uid));
  const zoneComune = d.zone.filter((z) => (zone.get(z.nome) ?? d.territorio) === comune);
  const nomi = new Set(zoneComune.map((z) => z.nome));
  return {
    ...d,
    comune,
    zone: zoneComune,
    annunci,
    aste: d.aste.filter(di),
    commerciali: (d.commerciali ?? []).filter(di),
    // mediane fuori da ogni microzona (se ci sono) restano al comune principale, come i loro annunci
    mediane: d.mediane.filter((m) => nomi.has(m.microzona) ||
      (comune === d.territorio && !d.zone.some((z) => z.nome === m.microzona))),
    frazionabili: d.frazionabili.filter((f) => uids.has(f.uid)),
  };
}

/** "Villafranca di Verona" -> "Villafranca", per i titoli e il menu su telefono. */
export const nomeCorto = (c: string) => c.replace(/\s+di\s+(Verona|Valpolicella)$/, "");
