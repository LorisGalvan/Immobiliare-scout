import { DEMO, supabase } from "./supabase";
import type {
  Annuncio, ControlloFonte, Dataset, Esecuzione, Venduto, FasePipeline, Frazionabile, Mediana, NotaPipeline, Prezzo, SchedaPipeline, Valutazione,
  VocePipeline, Zona, Operazione, VendutaManuale, SchedaVenduta,
} from "./types";
import type { Parametri } from "./operazione";

// ---------------------------------------------------------------- DEMO
interface DemoFile {
  territorio: string;
  generato: string;
  soglia_occasione_pct: number;
  fasce: string[];
  zone: Zona[];
  annunci: Annuncio[];
  prezzi: Prezzo[];
  mediane: Mediana[];
  frazionabili: Frazionabile[];
}
let demoCache: Promise<DemoFile> | null = null;
const demo = (): Promise<DemoFile> => (demoCache ??= fetch("./demo.json").then((r) => r.json() as Promise<DemoFile>));

const eAsta = (a: Annuncio) => a.tipo_vendita === "asta" || a.tipo_vendita === "possibile_asta";
const eCommerciale = (a: Annuncio) => a.tipo_vendita === "commerciale";
/** Separa aste e negozi/uffici dalle case in vendita: non entrano in mediane, occasioni e mappa. */
const dividi = (tutti: Annuncio[]) => ({
  annunci: tutti.filter((a) => !eAsta(a) && !eCommerciale(a)),
  aste: tutti.filter(eAsta),
  commerciali: tutti.filter(eCommerciale),
});

// ---------------------------------------------------------------- Supabase
async function tutte<T>(table: string, filtro: (q: any) => any, cols = "*"): Promise<T[]> {
  const out: T[] = [];
  const passo = 1000;
  for (let da = 0; ; da += passo) {
    const { data, error } = await filtro(supabase!.from(table).select(cols)).range(da, da + passo - 1);
    if (error) throw error;
    out.push(...(data as T[]));
    if (!data || data.length < passo) break;
  }
  return out;
}

export async function territori(): Promise<string[]> {
  if (DEMO) return [(await demo()).territorio];
  const rows = await tutte<{ territorio: string }>("zone", (q) => q, "territorio");
  return [...new Set(rows.map((r) => r.territorio))].sort();
}

export async function caricaDataset(territorio: string): Promise<Dataset> {
  if (DEMO) {
    const d = await demo();
    const { annunci, aste, commerciali } = dividi(d.annunci);
    return {
      territorio: d.territorio,
      zone: d.zone,
      annunci,
      aste,
      commerciali,
      mediane: d.mediane,
      frazionabili: d.frazionabili,
      soglia: d.soglia_occasione_pct,
      fasce: d.fasce,
      ultimaEsecuzione: {
        territorio: d.territorio, ts: d.generato, annunci: annunci.length,
        occasioni: annunci.filter((a) => a.occasione).length, frazionabili: d.frazionabili.length, report_xlsx: null,
      },
    };
  }
  const eq = (q: any) => q.eq("territorio", territorio);
  const [zone, tutti, mediane, frazionabili, esec] = await Promise.all([
    tutte<Zona>("zone", (q) => eq(q).order("ordine")),
    tutte<Annuncio>("annunci", eq),
    tutte<Mediana>("mediane", eq),
    tutte<Frazionabile>("frazionabili", eq),
    supabase!.from("esecuzioni").select("*").eq("territorio", territorio).order("ts", { ascending: false }).limit(1),
  ]);
  const ult = (esec.data?.[0] as Esecuzione) ?? null;
  const { annunci, aste, commerciali } = dividi(tutti);
  return {
    territorio, zone, annunci, aste, commerciali, mediane, frazionabili, ultimaEsecuzione: ult,
    soglia: -15, fasce: ["30/50", "50/70", "70/100", "100+"],
  };
}

export async function prezzi(uid: string): Promise<Prezzo[]> {
  if (DEMO) return (await demo()).prezzi.filter((p) => p.uid === uid).sort((a, b) => a.data.localeCompare(b.data));
  const { data, error } = await supabase!.from("prezzi").select("*").eq("uid", uid).order("data");
  if (error) throw error;
  return data as Prezzo[];
}

export async function urlReport(path: string): Promise<string | null> {
  if (DEMO || !path) return null;
  const { data } = await supabase!.storage.from("report").createSignedUrl(path, 3600);
  return data?.signedUrl ?? null;
}

// ---------------------------------------------------------------- Valutazioni (lavoro di squadra)
const LS = "scout-valutazioni-demo";
const leggiLS = (): Valutazione[] => {
  try { return JSON.parse(localStorage.getItem(LS) || "[]"); } catch { return []; }
};

export async function valutazioni(uid?: string): Promise<Valutazione[]> {
  if (DEMO) return leggiLS().filter((v) => !uid || v.uid === uid);
  let q = supabase!.from("valutazioni").select("*");
  if (uid) q = q.eq("uid", uid);
  const { data, error } = await q;
  if (error) throw error;
  return data as Valutazione[];
}

export async function salvaValutazione(v: Pick<Valutazione, "uid" | "stato" | "nota">, userId: string, email: string) {
  const rec: Valutazione = { ...v, user_id: userId, user_email: email, aggiornato: new Date().toISOString() };
  if (DEMO) {
    const all = leggiLS().filter((x) => !(x.uid === v.uid && x.user_id === userId));
    try { localStorage.setItem(LS, JSON.stringify([...all, rec])); } catch { /* storage non disponibile */ }
    return;
  }
  const { error } = await supabase!.from("valutazioni").upsert(
    { uid: v.uid, user_id: userId, stato: v.stato, nota: v.nota, aggiornato: rec.aggiornato },
    { onConflict: "uid,user_id" },
  );
  if (error) throw error;
}

// ---------------------------------------------------------------- Pipeline (immobili interessanti)
// Tabelle "pipeline" e "pipeline_note" (migrazione 004): non dipendono da annunci, quindi
// l'aggiornamento giornaliero del bot non le tocca.
const LS_P = "scout-pipeline-demo";
const LS_N = "scout-pipeline-note-demo";
const leggiDemo = <T,>(k: string): T[] => {
  try { return JSON.parse(localStorage.getItem(k) || "[]"); } catch { return []; }
};
const scriviDemo = (k: string, v: unknown) => {
  try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage non disponibile */ }
};

export async function pipeline(): Promise<VocePipeline[]> {
  if (DEMO) return leggiDemo<VocePipeline>(LS_P);
  return tutte<VocePipeline>("pipeline", (q) => q);
}

export async function notePipeline(): Promise<NotaPipeline[]> {
  if (DEMO) return leggiDemo<NotaPipeline>(LS_N);
  return tutte<NotaPipeline>("pipeline_note", (q) => q.order("creato", { ascending: false }));
}

/** Mette l'annuncio in pipeline; se c'è già non cambia nulla. */
export async function entraInPipeline(uid: string, territorio: string, fase: FasePipeline, scheda: SchedaPipeline, email: string) {
  const ora = new Date().toISOString();
  const rec: VocePipeline = { uid, territorio, fase, scheda, prossimo_passo: null, entrato: ora, aggiornato: ora, aggiornato_da: email };
  if (DEMO) {
    const all = leggiDemo<VocePipeline>(LS_P);
    if (!all.some((p) => p.uid === uid)) scriviDemo(LS_P, [...all, rec]);
    return;
  }
  const { error } = await supabase!.from("pipeline").upsert(
    { uid, territorio, fase, scheda, entrato: ora, aggiornato: ora },
    { onConflict: "uid", ignoreDuplicates: true },
  );
  if (error) throw error;
}

export async function aggiornaPipeline(uid: string, campi: Partial<Pick<VocePipeline, "fase" | "prossimo_passo">>, email: string) {
  const agg = { ...campi, aggiornato: new Date().toISOString(), aggiornato_da: email };
  if (DEMO) {
    scriviDemo(LS_P, leggiDemo<VocePipeline>(LS_P).map((p) => (p.uid === uid ? { ...p, ...agg } : p)));
    return;
  }
  const { error } = await supabase!.from("pipeline").update(agg).eq("uid", uid);
  if (error) throw error;
}

export async function aggiungiNota(uid: string, testo: string, fase: FasePipeline | null, userId: string, email: string) {
  if (DEMO) {
    const all = leggiDemo<NotaPipeline>(LS_N);
    const id = Math.max(0, ...all.map((n) => n.id)) + 1;
    scriviDemo(LS_N, [{ id, uid, user_id: userId, user_email: email, testo, fase, creato: new Date().toISOString() }, ...all]);
    return;
  }
  const { error } = await supabase!.from("pipeline_note").insert({ uid, testo, fase });
  if (error) throw error;
}

export async function cancellaNota(id: number) {
  if (DEMO) {
    scriviDemo(LS_N, leggiDemo<NotaPipeline>(LS_N).filter((n) => n.id !== id));
    return;
  }
  const { error } = await supabase!.from("pipeline_note").delete().eq("id", id);
  if (error) throw error;
}

// ---------------------------------------------------------------- Trend vendite (migrazione 005)
// Tabelle "vendite" e "controlli_fonti": il bot le ripubblica a ogni giro dal suo archivio.
export async function vendite(territorio: string): Promise<{ vendite: Venduto[]; controlli: ControlloFonte[] }> {
  if (DEMO) {
    // demo: gli annunci "rimossi di recente" fanno da immobili spariti
    const d = await demo();
    const v = d.annunci.filter((a) => !a.attivo && a.removed_at && !eAsta(a) && !eCommerciale(a)).map((a): Venduto => ({
      uid: a.uid, territorio: d.territorio, comune: null, microzona: a.microzona, tipologia: null, fascia: a.fascia,
      mq: a.mq, locali: a.locali, piano: a.piano, stato: a.stato, privato: a.privato, agenzia: a.agenzia,
      titolo: a.titolo, indirizzo: a.indirizzo, url: a.url, source: a.source, fonti: [a.source], lat: a.lat, lon: a.lon,
      prezzo_iniziale: a.prezzo_iniziale ?? a.prezzo, prezzo_finale: a.prezzo, prezzo_mq_finale: a.prezzo_mq,
      ribasso_pct: a.ribasso_pct, n_ribassi: (a.ribasso_pct ?? 0) < 0 ? 1 : 0, first_seen: a.first_seen,
      last_seen: a.last_seen, removed_at: a.removed_at!, giorni_online: a.giorni_online, doppioni: a.doppioni,
    }));
    return { vendite: v, controlli: [] };
  }
  const eq = (q: any) => q.eq("territorio", territorio);
  const [v, c] = await Promise.all([
    tutte<Venduto>("vendite", (q) => eq(q).order("removed_at", { ascending: false })),
    tutte<ControlloFonte>("controlli_fonti", eq),
  ]);
  return { vendite: v, controlli: c };
}

// ---------------------------------------------------------------- Calcolo operazione (migrazione 007)
// Tabella "operazioni": i valori scritti a mano nella scheda di ogni immobile. Non dipende da annunci.
const LS_O = "scout-operazioni-demo";

export async function operazione(uid: string): Promise<Operazione | null> {
  if (DEMO) return leggiDemo<Operazione>(LS_O).find((o) => o.uid === uid) ?? null;
  const { data, error } = await supabase!.from("operazioni").select("*").eq("uid", uid).maybeSingle();
  if (error) throw error;
  return (data as Operazione) ?? null;
}

/** uid degli immobili con un calcolo salvato (per il segno sulla Pipeline). */
export async function uidOperazioni(): Promise<string[]> {
  if (DEMO) return leggiDemo<Operazione>(LS_O).map((o) => o.uid);
  const rows = await tutte<{ uid: string }>("operazioni", (q) => q, "uid");
  return rows.map((r) => r.uid);
}

export async function salvaOperazione(uid: string, territorio: string | null, parametri: Partial<Parametri>, email: string) {
  const rec: Operazione = { uid, territorio, parametri, aggiornato: new Date().toISOString(), aggiornato_da: email };
  if (DEMO) {
    scriviDemo(LS_O, [...leggiDemo<Operazione>(LS_O).filter((o) => o.uid !== uid), rec]);
    return;
  }
  const { error } = await supabase!.from("operazioni").upsert(
    { uid, territorio, parametri, aggiornato: rec.aggiornato, aggiornato_da: email }, { onConflict: "uid" },
  );
  if (error) throw error;
}

export async function cancellaOperazione(uid: string) {
  if (DEMO) {
    scriviDemo(LS_O, leggiDemo<Operazione>(LS_O).filter((o) => o.uid !== uid));
    return;
  }
  const { error } = await supabase!.from("operazioni").delete().eq("uid", uid);
  if (error) throw error;
}

// ---------------------------------------------------------------- Vendute segnate a mano (migrazione 009)
// Tabella "vendute_manuali": non dipende da annunci, l'aggiornamento giornaliero del bot non la tocca.
const LS_V = "scout-vendute-demo";

export async function venduteManuali(): Promise<VendutaManuale[]> {
  if (DEMO) return leggiDemo<VendutaManuale>(LS_V);
  return tutte<VendutaManuale>("vendute_manuali", (q) => q.order("data_vendita", { ascending: false }));
}

export async function segnaVenduta(
  v: { uid: string; territorio: string | null; comune: string | null; scheda: SchedaVenduta;
       data_vendita: string; prezzo_vendita: number | null; nota: string | null },
  email: string,
) {
  const rec: VendutaManuale = { ...v, segnato: new Date().toISOString(), segnato_da: email };
  if (DEMO) {
    scriviDemo(LS_V, [...leggiDemo<VendutaManuale>(LS_V).filter((x) => x.uid !== v.uid), rec]);
    return;
  }
  const { error } = await supabase!.from("vendute_manuali").upsert(
    { ...v, segnato: rec.segnato, segnato_da: email }, { onConflict: "uid" },
  );
  if (error) throw error;
}

/** Annulla: la casa torna "in vendita" nelle liste e sparisce dalle vendite confermate. */
export async function annullaVenduta(uid: string) {
  if (DEMO) {
    scriviDemo(LS_V, leggiDemo<VendutaManuale>(LS_V).filter((x) => x.uid !== uid));
    return;
  }
  const { error } = await supabase!.from("vendute_manuali").delete().eq("uid", uid);
  if (error) throw error;
}
