// Cambio di destinazione d'uso (negozio/ufficio -> casa): funzioni pure, provate da tests/sito/conversione.test.ts.
// I default sono quelli di config.yaml -> commerciali: se cambiano lì, aggiornali qui.

export const DEFAULT_CONVERSIONE = {
  oneri_mq: 50,        // oneri e contributo di costruzione del cambio d'uso, €/mq (dipende dal Comune)
  pratiche: 6000,      // progetto, permesso/SCIA, agibilità, accatastamento, APE
  adeguamenti: 5000,   // finestre, isolamento del pavimento, altezze... a corpo
  mq_min_casa: 28,     // sotto questa superficie non può diventare un'abitazione
};

/** Requisiti da controllare prima di fare un'offerta (note, non calcoli). */
export const REQUISITI: string[] = [
  "Il Piano degli Interventi del Comune deve ammettere la residenza in quella zona e a quel piano (alcuni Comuni lo vietano ai piani terra sulle vie commerciali).",
  "Altezza interna di almeno 2,70 m (2,40 m per bagni, corridoi e ripostigli).",
  "Finestre apribili pari ad almeno 1/8 della superficie di ogni stanza (aeroilluminazione).",
  "Almeno 28 mq per un monolocale per una persona, 38 mq per due persone, compreso il bagno.",
  "Regolamento di condominio: alcuni vietano di cambiare l'uso delle unità.",
  "Oneri e contributo di costruzione, ed eventuali parcheggi da monetizzare: chiedere all'Ufficio Edilizia del Comune.",
  "Nuova categoria catastale (da C/1 negozio o A/10 ufficio ad A/2 o A/3) con le imposte che cambiano di conseguenza.",
];

export interface CostiConversione { oneri_mq: number; pratiche: number; adeguamenti: number }

export interface VoceConversione { voce: string; importo: number }

/** Voci da aggiungere ai costi del Calcolo operazione (come "Extra a corpo"). */
export function vociCambioUso(mq: number | null | undefined, c: CostiConversione = DEFAULT_CONVERSIONE): VoceConversione[] {
  const m = mq != null && mq > 0 ? mq : 0;
  return [
    { voce: "Cambio d'uso: oneri comunali", importo: Math.round(m * c.oneri_mq) },
    { voce: "Cambio d'uso: progetto e pratiche", importo: c.pratiche },
    { voce: "Cambio d'uso: adeguamenti (finestre, altezze...)", importo: c.adeguamenti },
  ].filter((v) => v.importo > 0);
}

export const PREFISSO_VOCI = "Cambio d'uso:";

/** Sostituisce nelle voci extra quelle del cambio d'uso (le altre restano com'erano). */
export function conVociCambioUso<T extends VoceConversione>(extra: T[], nuove: VoceConversione[]): VoceConversione[] {
  return [...extra.filter((e) => !e.voce.startsWith(PREFISSO_VOCI)), ...nuove];
}

/** Indizi del bot: "+ ..." a favore, "− ..." contro. */
export function separaIndizi(indizi: string[] | null | undefined): { pro: string[]; contro: string[] } {
  const pro: string[] = [], contro: string[] = [];
  for (const i of indizi ?? []) {
    if (i.startsWith("+")) pro.push(i.slice(1).trim());
    else if (i.startsWith("−") || i.startsWith("-")) contro.push(i.slice(1).trim());
  }
  return { pro, contro };
}

/** In zona industriale o artigianale (dal testo o dalla mappa): lì la residenza non è ammessa. */
export const zonaIndustriale = (indizi: string[] | null | undefined) =>
  separaIndizi(indizi).contro.some((c) => c.startsWith("zona industriale"));

/** Al piano terra (o rialzato). Senza il piano scritto: i negozi e gli altri locali si tengono, gli uffici no
 *  (di solito sono ai piani alti). */
export function alPianoTerra(a: { piano?: string | null; categoria?: string | null }): boolean {
  if (a.piano) return a.piano === "T" || a.piano === "R";
  return a.categoria !== "ufficio";
}

export const CATEGORIE: Record<string, string> = {
  negozio: "Negozio",
  "locale commerciale": "Locale commerciale",
  ufficio: "Ufficio",
  laboratorio: "Laboratorio",
  magazzino: "Magazzino",
};
