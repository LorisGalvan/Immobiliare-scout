import type { Annuncio, Dataset } from "./types";

/**
 * Comune di ogni annuncio, per il menu in alto a destra (Verona, Villafranca, San Giovanni Lupatoto…).
 * Il bot lo pubblica nella colonna "comune"; nei dati pubblicati prima si ricava dalla microzona
 * (ogni microzona sa di che comune è). Senza nessuno dei due è il comune principale del territorio.
 */
export interface ConteggioComune { nome: string; attivi: number; citta: string }

export function comuneZone(d: Dataset): Map<string, string> {
  const m = new Map<string, string>();
  for (const z of d.zone) {
    const c = z.props?.comune;
    if (typeof c === "string" && c) m.set(z.nome, c);
  }
  return m;
}

/** Città (mercato) di ogni comune: Verona per il suo hinterland, Vicenza per il suo. La scrive il bot nelle microzone. */
export function cittaComuni(d: Dataset): Map<string, string> {
  const m = new Map<string, string>([[d.territorio, d.territorio]]);
  for (const z of d.zone) {
    const { comune, citta } = z.props ?? {};
    if (typeof comune === "string" && typeof citta === "string" && comune && citta) m.set(comune, citta);
  }
  return m;
}

/** Voce del menu che prende una città con tutti i suoi comuni vicini. */
export const nomeGruppo = (citta: string) => `${citta} e hinterland`;

/** Il comune rientra nella scelta del menu? "" = tutti, un comune, oppure "Vicenza e hinterland". */
export function nellaScelta(comune: string, scelta: string, citta: Map<string, string>, principale: string): boolean {
  return !scelta || comune === scelta || nomeGruppo(citta.get(comune) ?? principale) === scelta;
}

/** Le città presenti (la principale per prima) coi loro comuni, per il menu. */
export function gruppiComuni(comuni: ConteggioComune[]): { citta: string; nome: string; attivi: number; comuni: ConteggioComune[] }[] {
  const g = new Map<string, ConteggioComune[]>();
  for (const c of comuni) g.set(c.citta, [...(g.get(c.citta) ?? []), c]);
  return [...g.entries()].map(([citta, cc]) => ({ citta, nome: nomeGruppo(citta), attivi: cc.reduce((s, c) => s + c.attivi, 0), comuni: cc }));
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
  const citta = cittaComuni(d);
  // prima la città principale coi suoi comuni, poi le altre; in ogni gruppo il capoluogo per primo
  return [...n.entries()]
    .map(([nome, attivi]) => ({ nome, attivi, citta: citta.get(nome) ?? d.territorio }))
    .sort((a, b) => Number(b.citta === d.territorio) - Number(a.citta === d.territorio) || a.citta.localeCompare(b.citta, "it") ||
      Number(b.nome === b.citta) - Number(a.nome === a.citta) || a.nome.localeCompare(b.nome, "it"));
}

/** Lo stesso dataset con solo gli annunci, le aste, le microzone e le mediane di un comune (o di una città e hinterland). */
export function filtraPerComune(d: Dataset, comune: string): Dataset {
  const zone = comuneZone(d);
  const citta = cittaComuni(d);
  const ok = (c: string) => nellaScelta(c, comune, citta, d.territorio);
  const di = (a: Annuncio) => ok(comuneDi(a, zone, d.territorio));
  const annunci = d.annunci.filter(di);
  const uids = new Set(annunci.map((a) => a.uid));
  const zoneComune = d.zone.filter((z) => ok(zone.get(z.nome) ?? d.territorio));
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
      (ok(d.territorio) && !d.zone.some((z) => z.nome === m.microzona))),
    frazionabili: d.frazionabili.filter((f) => uids.has(f.uid)),
  };
}

/** "Villafranca di Verona" -> "Villafranca", per i titoli e il menu su telefono. */
export const nomeCorto = (c: string) => c.replace(/\s+di\s+(Verona|Valpolicella)$/, "");
