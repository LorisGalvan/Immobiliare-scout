// Chat del sito: risponde alle domande sui risultati del bot (annunci, mediane, aste, frazionabili).
//
// Gira su Supabase (Edge Function), così la chiave di Claude resta sul server e non finisce mai
// nel sito pubblico. Solo gli utenti che hanno fatto il login possono usarla: la funzione legge i dati
// con il token dell'utente, quindi valgono gli stessi permessi del sito.
//
// Installazione (una volta, vedi SITO_WEB.md):
//   supabase secrets set ANTHROPIC_API_KEY=sk-ant-...
//   supabase functions deploy chiedi
import Anthropic from "npm:@anthropic-ai/sdk@1.5.0";
import { createClient, type SupabaseClient } from "npm:@supabase/supabase-js@2.45.4";
import {
  contoFrazionamento,
  fasciaDi,
  type FiltroStato,
  interpretaRicerca,
  limitiFascia,
  MIN_CAMPIONE,
  mqUnita,
  riferimento,
  scegliMicrozona,
  statiDi,
  statistiche,
  entraNelCampione,
} from "./calcoli.ts";

const MODELLO = "claude-opus-5-5";
const MAX_GIRI_STRUMENTI = 8;
const MAX_DOMANDA = 2000;
const MAX_STORICO = 12;

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { ...CORS, "Content-Type": "application/json" } });

// ---------------------------------------------------------------- dati
const COLONNE = "uid,source,url,titolo,indirizzo,microzona,fascia,prezzo,mq,prezzo_mq,riferimento_mq," +
  "scostamento_pct,base_confronto,occasione,giorni_online,ribasso_pct,piano,stato,agenzia,privato,first_seen," +
  "flags,tipo_vendita,prezzo_base,offerta_minima,data_asta,scostamento_minima_pct,valore_mercato,diritto,occupazione";
const COLONNE_SENZA_ASTE = COLONNE.split(",").filter((c) =>
  !["tipo_vendita", "prezzo_base", "offerta_minima", "data_asta", "scostamento_minima_pct", "valore_mercato",
    "diritto", "occupazione"].includes(c)
).join(",");

type Filtri = {
  tipo: "compravendita" | "asta" | "tutti";
  microzona: string | null;
  fascia: string | null;
  prezzo_min: number | null;
  prezzo_max: number | null;
  mq_min: number | null;
  mq_max: number | null;
  solo_occasioni: boolean;
  ordina: "scostamento" | "prezzo" | "prezzo_mq" | "recenti" | "data_asta" | "giorni_online";
  limite: number;
  stato?: FiltroStato;
  solo_privati?: boolean;
};

const arrotonda = (r: Record<string, unknown>) => {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(r)) {
    if (v === null || v === undefined || (Array.isArray(v) && !v.length)) continue;
    out[k] = typeof v === "number" ? Math.round(v * 10) / 10 : v;
  }
  return out;
};

async function cercaAnnunci(db: SupabaseClient, territorio: string, f: Filtri, conAste: boolean) {
  let q = db.from("annunci").select(conAste ? COLONNE : COLONNE_SENZA_ASTE)
    .eq("territorio", territorio).eq("attivo", true);
  if (conAste && f.tipo === "compravendita") q = q.eq("tipo_vendita", "compravendita");
  if (conAste && f.tipo === "asta") q = q.in("tipo_vendita", ["asta", "possibile_asta"]);
  if (!conAste && f.tipo === "asta") return { errore: "Le aste non sono ancora nel database (manca la migrazione 003)." };
  if (f.microzona) q = q.ilike("microzona", `%${f.microzona}%`);
  if (f.fascia) q = q.eq("fascia", f.fascia);
  if (f.prezzo_min != null) q = q.gte("prezzo", f.prezzo_min);
  if (f.prezzo_max != null) q = q.lte("prezzo", f.prezzo_max);
  if (f.mq_min != null) q = q.gte("mq", f.mq_min);
  if (f.mq_max != null) q = q.lte("mq", f.mq_max);
  if (f.solo_occasioni) q = q.eq("occasione", true);
  const stati = statiDi(f.stato ?? "tutti");
  if (stati) q = q.in("stato", stati);
  if (f.solo_privati) q = q.eq("privato", true);
  const ordine: Record<Filtri["ordina"], [string, boolean]> = {
    scostamento: ["scostamento_pct", true], prezzo: ["prezzo", true], prezzo_mq: ["prezzo_mq", true],
    recenti: ["first_seen", false], data_asta: ["data_asta", true], giorni_online: ["giorni_online", false],
  };
  const [col, asc] = ordine[f.ordina] ?? ordine.scostamento;
  q = q.order(conAste || col !== "data_asta" ? col : "scostamento_pct", { ascending: asc, nullsFirst: false })
    .limit(Math.min(Math.max(f.limite || 20, 1), 50));
  const { data, error } = await q;
  if (error) return { errore: error.message };
  return { n: data?.length ?? 0, annunci: (data ?? []).map((r) => arrotonda(r as unknown as Record<string, unknown>)) };
}

async function contesto(db: SupabaseClient, territorio: string) {
  const [med, esec, zone, fraz] = await Promise.all([
    db.from("mediane").select("microzona,fascia,n,mediana_mq,mediana_zona,n_zona").eq("territorio", territorio),
    db.from("esecuzioni").select("ts,annunci,occasioni,frazionabili").eq("territorio", territorio)
      .order("ts", { ascending: false }).limit(1),
    db.from("zone").select("nome").eq("territorio", territorio).order("ordine"),
    db.from("frazionabili").select("uid,n_unita,mq_unita,valore_post,costi_totali,margine,margine_pct,indizi")
      .eq("territorio", territorio).order("margine_pct", { ascending: false }).limit(30),
  ]);
  const aste = await db.from("annunci").select("tipo_vendita").eq("territorio", territorio).eq("attivo", true)
    .neq("tipo_vendita", "compravendita");
  const conAste = !aste.error;
  const righeMed = (med.data ?? []).map((m) =>
    [m.microzona, m.fascia, m.n, Math.round(m.mediana_mq ?? 0), Math.round(m.mediana_zona ?? 0), m.n_zona].join(";")
  );
  const testo = [
    `Territorio: ${territorio}.`,
    esec.data?.[0]
      ? `Ultima esecuzione del bot: ${esec.data[0].ts}; annunci analizzati ${esec.data[0].annunci}, occasioni ${esec.data[0].occasioni}, frazionabili ${esec.data[0].frazionabili}.`
      : "Nessuna esecuzione registrata.",
    conAste ? `Aste attive (compresi i casi da verificare): ${aste.data?.length ?? 0}.` : "Aste: non ancora nel database.",
    `Microzone: ${(zone.data ?? []).map((z) => z.nome).join(", ")}.`,
    "",
    "Mediane del mercato libero (aste escluse). Colonne: microzona;fascia mq;n annunci;mediana €/mq della fascia;mediana €/mq della zona intera;n zona",
    ...righeMed,
    "",
    "Candidati al frazionamento (i migliori per margine %):",
    JSON.stringify((fraz.data ?? []).map(arrotonda)),
  ].join("\n");
  return { testo, conAste, zone: (zone.data ?? []).map((z) => String(z.nome)) };
}

// ---------------------------------------------------------------- annuncio per codice / link / indirizzo
const COLONNE_SCHEDA = ",descrizione,bagni,locali,ascensore,attivo,removed_at,prezzo_iniziale,last_seen,doppioni";

async function cercaPerRicerca(db: SupabaseClient, territorio: string, ricerca: string, conAste: boolean, limite = 5) {
  const cols = (conAste ? COLONNE : COLONNE_SENZA_ASTE) + COLONNE_SCHEDA;
  const r = interpretaRicerca(ricerca);
  const base = () => db.from("annunci").select(cols).eq("territorio", territorio);
  let righe: Record<string, unknown>[] = [];
  let come = "";
  if (r.uid) {
    const { data, error } = await base().eq("uid", r.uid).limit(1);
    if (error) return { errore: error.message };
    righe = (data ?? []) as unknown as Record<string, unknown>[];
    come = "codice";
  }
  if (!righe.length && r.numeri.length) {
    const or = r.numeri.map((n) => `uid.ilike.*${n}*,url.ilike.*${n}*`).join(",");
    const { data, error } = await base().or(or).limit(limite);
    if (error) return { errore: error.message };
    righe = (data ?? []) as unknown as Record<string, unknown>[];
    come = "numero nel codice o nel link";
    if (!righe.length) {
      // può essere il doppione di un altro annuncio (stesso immobile su un altro portale)
      const { data: conDoppi } = await db.from("annunci").select("uid,doppioni").eq("territorio", territorio)
        .not("doppioni", "eq", "[]").limit(5000);
      const uids = (conDoppi ?? []).filter((x) =>
        r.numeri.some((n) => JSON.stringify(x.doppioni ?? []).includes(n))
      ).map((x) => x.uid as string).slice(0, limite);
      if (uids.length) {
        const { data } = await base().in("uid", uids);
        righe = (data ?? []) as unknown as Record<string, unknown>[];
        come = "doppione: lo stesso immobile è pubblicato anche su un altro portale, questa è la scheda principale";
      }
    }
  }
  if (!righe.length && r.testo) {
    const t = r.testo;
    const { data, error } = await base().or(`indirizzo.ilike."*${t}*",titolo.ilike."*${t}*"`)
      .order("attivo", { ascending: false }).limit(limite);
    if (error) return { errore: error.message };
    righe = (data ?? []) as unknown as Record<string, unknown>[];
    come = "testo nell'indirizzo o nel titolo";
  }
  return { righe, come };
}

async function trovaAnnuncio(db: SupabaseClient, territorio: string, ricerca: string, conAste: boolean) {
  const esito = await cercaPerRicerca(db, territorio, ricerca, conAste);
  if ("errore" in esito) return esito;
  const { righe, come } = esito;
  if (!righe.length) {
    return {
      n: 0,
      nota: "Annuncio non presente nel database del sito. Può non essere mai stato raccolto (portale non letto " +
        "nell'ultimo aggiornamento) oppure essere stato scartato dai filtri del bot (tipologia, mq o prezzo mancanti " +
        "o fuori soglia, fuori territorio). Chiedi mq, prezzo e indirizzo o microzona: con questi dati il calcolo si fa lo stesso.",
    };
  }
  const uids = righe.map((x) => String(x.uid));
  const zone = [...new Set(righe.map((x) => x.microzona).filter(Boolean))] as string[];
  const [fraz, med] = await Promise.all([
    db.from("frazionabili").select("uid,n_unita,mq_unita,mediana_piccole_mq,n_campione_piccole,valore_post,costi_totali,margine,margine_pct,indizi")
      .eq("territorio", territorio).in("uid", uids),
    zone.length
      ? db.from("mediane").select("microzona,fascia,n,mediana_mq,mediana_zona,n_zona").eq("territorio", territorio).in("microzona", zone)
      : Promise.resolve({ data: [] as Record<string, unknown>[] }),
  ]);
  const annunci = righe.map((x) => {
    const a = arrotonda(x);
    if (typeof a.descrizione === "string" && a.descrizione.length > 1500) a.descrizione = a.descrizione.slice(0, 1500) + "…";
    if (x.attivo === false) a.nota = `non più online (tolto il ${x.removed_at ?? "?"})`;
    if (!x.microzona) a.nota_zona = "senza microzona: fuori dalle zone disegnate o posizione mancante";
    const f = (fraz.data ?? []).find((y) => y.uid === x.uid);
    if (f) a.frazionamento_bot = arrotonda(f);
    a.mediane_microzona = (med.data ?? []).filter((m) => m.microzona === x.microzona).map(arrotonda);
    return a;
  });
  return { n: annunci.length, trovato_per: come, annunci };
}

// ---------------------------------------------------------------- mediane su misura
type RigaMediana = { uid: string; url: string; indirizzo: string; mq: number; prezzo: number; prezzo_mq: number; stato: string };

async function campione(
  db: SupabaseClient, territorio: string, microzona: string, stati: string[] | null,
  mq: [number | null, number | null], conAste: boolean,
) {
  let q = db.from("annunci").select("uid,url,indirizzo,mq,prezzo,prezzo_mq,stato,attivo,removed_at,base_confronto")
    .eq("territorio", territorio).eq("microzona", microzona);
  if (conAste) q = q.eq("tipo_vendita", "compravendita");
  if (stati) q = q.in("stato", stati);
  if (mq[0] != null) q = q.gte("mq", mq[0]);
  if (mq[1] != null) q = q.lt("mq", mq[1]);
  const { data, error } = await q.limit(2000);
  if (error) return { errore: error.message };
  const oggi = new Date();
  const righe = ((data ?? []) as unknown as (RigaMediana & Record<string, unknown>)[])
    .filter((r) => entraNelCampione(r as never, oggi));
  return { righe, stat: statistiche(righe.map((r) => Number(r.prezzo_mq))) };
}

type InputMediana = {
  microzona: string;
  fascia: string | null;
  mq_min: number | null;
  mq_max: number | null;
  stato: FiltroStato;
  mostra_annunci: boolean;
};

async function medianaSuMisura(db: SupabaseClient, territorio: string, zone: string[], i: InputMediana, conAste: boolean) {
  const mz = scegliMicrozona(i.microzona, zone);
  if ("errore" in mz) return mz;
  let range: [number | null, number | null] = [i.mq_min, i.mq_max];
  if (i.fascia) {
    const l = limitiFascia(i.fascia);
    if (!l) return { errore: `fascia sconosciuta: ${i.fascia} (usa 30/50, 50/70, 70/100 o 100+)` };
    range = l;
  }
  const c = await campione(db, territorio, mz.nome, statiDi(i.stato), range, conAste);
  if ("errore" in c) return c;
  const out: Record<string, unknown> = {
    microzona: mz.nome,
    stato: i.stato,
    mq: range[0] == null && range[1] == null ? "tutte le metrature" : `da ${range[0] ?? 0} a meno di ${range[1] ?? "∞"} mq`,
    ...c.stat,
    affidabile: c.stat.n >= MIN_CAMPIONE,
  };
  if (c.stat.n < MIN_CAMPIONE) out.nota = `meno di ${MIN_CAMPIONE} annunci: mediana non affidabile`;
  if (i.mostra_annunci) {
    out.annunci = c.righe.sort((a, b) => a.prezzo_mq - b.prezzo_mq).slice(0, 25)
      .map((r) => arrotonda({ url: r.url, indirizzo: r.indirizzo, mq: r.mq, prezzo: r.prezzo, prezzo_mq: r.prezzo_mq, stato: r.stato }));
  }
  return out;
}

// ---------------------------------------------------------------- conto del frazionamento
type InputFraz = {
  annuncio: string | null;
  microzona: string | null;
  mq: number | null;
  prezzo: number | null;
  n_unita: number | null;
  mq_unita: number | null;
  riferimento: "tutti" | "nuovo_ottimo" | "entrambi";
  lavori_mq: number | null;
  margine_obiettivo_pct: number | null;
};

async function calcolaFrazionamento(db: SupabaseClient, territorio: string, zone: string[], i: InputFraz, conAste: boolean) {
  // i campi numerici facoltativi arrivano come 0 = "usa il default" (Claude accetta al massimo 16 campi nullabili)
  const nz = (x: number | null | undefined) => (x == null || !(x > 0) ? null : x);
  i = { ...i, n_unita: nz(i.n_unita), mq_unita: nz(i.mq_unita), lavori_mq: nz(i.lavori_mq), margine_obiettivo_pct: nz(i.margine_obiettivo_pct) };
  let mq = i.mq, prezzo = i.prezzo, microzona = i.microzona;
  let immobile: Record<string, unknown> | null = null;
  if (i.annuncio) {
    const e = await cercaPerRicerca(db, territorio, i.annuncio, conAste, 1);
    if ("errore" in e) return e;
    const a = e.righe[0];
    if (!a) {
      if (mq == null || microzona == null) {
        return { errore: `annuncio "${i.annuncio}" non trovato: servono almeno microzona e mq (e il prezzo per il margine)` };
      }
    } else {
      immobile = arrotonda({ uid: a.uid, url: a.url, indirizzo: a.indirizzo, microzona: a.microzona, mq: a.mq, prezzo: a.prezzo, stato: a.stato });
      mq ??= a.mq as number;
      prezzo ??= a.prezzo as number;
      microzona ??= a.microzona as string;
    }
  }
  if (!microzona) return { errore: "manca la microzona (l'annuncio non ne ha una): chiedila all'utente" };
  const mz = scegliMicrozona(microzona, zone);
  if ("errore" in mz) return mz;
  const n = Math.max(1, Math.round(i.n_unita ?? 2));
  const mqU = mqUnita(mq, n, i.mq_unita);
  if (mqU == null) return { errore: "servono i mq dell'immobile oppure i mq di ogni unità" };
  const fascia = fasciaDi(mqU);
  if (!fascia) return { errore: `unità da ${Math.round(mqU)} mq: fuori dalle fasce (minimo 30 mq)` };
  const descr = { fascia, microzona: mz.nome };

  const scenari: Record<string, unknown> = {};
  let medTutti: number | null = null, medNuovi: number | null = null;
  if (i.riferimento !== "nuovo_ottimo") {
    const { data } = await db.from("mediane").select("fascia,n,mediana_mq,mediana_zona,n_zona")
      .eq("territorio", territorio).eq("microzona", mz.nome);
    const righe = data ?? [];
    const f = righe.find((r) => r.fascia === fascia);
    const z = righe[0];
    const rif = riferimento(
      { mediana: f?.mediana_mq ?? null, n: f?.n ?? 0 },
      { mediana: z?.mediana_zona ?? null, n: z?.n_zona ?? 0 },
      descr,
    );
    medTutti = rif.mediana_mq;
    scenari.mediana_tutti_gli_stati = {
      base: rif.base,
      conto: rif.mediana_mq == null ? null : contoFrazionamento({
        mq, prezzo, n_unita: n, mq_unita: mqU, mediana_mq: rif.mediana_mq,
        lavori_mq: i.lavori_mq, margine_obiettivo_pct: i.margine_obiettivo_pct,
      }),
    };
  }
  if (i.riferimento !== "tutti") {
    const l = limitiFascia(fascia)!;
    const [cf, cz] = await Promise.all([
      campione(db, territorio, mz.nome, ["nuovo", "ottimo"], l, conAste),
      campione(db, territorio, mz.nome, ["nuovo", "ottimo"], [null, null], conAste),
    ]);
    if ("errore" in cf) return cf;
    if ("errore" in cz) return cz;
    const rif = riferimento(
      { mediana: cf.stat.mediana, n: cf.stat.n }, { mediana: cz.stat.mediana, n: cz.stat.n }, descr,
    );
    medNuovi = rif.mediana_mq;
    scenari.mediana_solo_nuovo_ottimo = {
      base: rif.base,
      conto: rif.mediana_mq == null ? null : contoFrazionamento({
        mq, prezzo, n_unita: n, mq_unita: mqU, mediana_mq: rif.mediana_mq,
        lavori_mq: i.lavori_mq, margine_obiettivo_pct: i.margine_obiettivo_pct,
      }),
    };
  }
  const out: Record<string, unknown> = {
    immobile: immobile ?? arrotonda({ microzona: mz.nome, mq, prezzo }),
    ipotesi: {
      n_unita: n,
      mq_unita: Math.round(mqU * 10) / 10,
      fascia_unita: fascia,
      mq_unita_calcolati: i.mq_unita == null ? "mq dell'immobile meno l'8% per muri e ingressi, diviso per le unità" : "dati dall'utente",
    },
    scenari,
  };
  if (medTutti != null && medNuovi != null) {
    out.premio_nuovo_ottimo_pct = Math.round((medNuovi / medTutti - 1) * 1000) / 10;
  }
  return out;
}

// ---------------------------------------------------------------- Claude
const SISTEMA = `Sei l'assistente del sito "Scout Immobili" di un investitore immobiliare. Rispondi in italiano, in modo diretto e concreto, come un collega esperto del mercato locale.

Come funziona il metodo:
- Il territorio è diviso in microzone tracciate lungo confini fisici (grandi strade, fiumi, ferrovie, quartieri).
- Per ogni microzona e fascia di superficie (30/50, 50/70, 70/100, 100+ mq) il bot calcola la mediana del prezzo al mq degli annunci in vendita.
- Lo scostamento % di un annuncio è la differenza tra il suo €/mq e quella mediana. Sotto la soglia (di solito -15%) è un'"occasione".
- Con meno di 3 annunci nella fascia la mediana non è affidabile e si usa quella della zona intera. Dillo quando succede.
- Le aste giudiziarie (riconosciute dal testo degli annunci o prese dal Portale delle Vendite Pubbliche) NON entrano nelle mediane. Sono confrontate con il mercato libero della loro microzona. Per le aste conta solo la piena proprietà: segnala quote, nuda proprietà, usufrutto e immobili occupati.
- I "frazionabili" sono immobili grandi che, divisi in unità piccole, potrebbero rendere di più.

Strumenti (usali, non fare i conti a mente):
- trova_annuncio: quando l'utente indica un annuncio preciso con un codice (es. idealista:35188972), un link, un numero o un indirizzo. Trova anche gli annunci non più online e i doppioni.
- cerca_annunci: per elenchi di annunci con filtri (zona, mq, prezzo, stato, solo privati).
- mediana_su_misura: mediana €/mq di una microzona con filtri che le mediane fisse non hanno: solo nuovo/ottimo (o un altro stato), una metratura precisa, l'elenco degli annunci usati.
- calcola_frazionamento: conto completo di un frazionamento (o di una semplice rivendita con n_unita = 1): valore delle unità, margine lordo sul prezzo, costi, margine netto e prezzo massimo da offrire. Accetta direttamente il codice o il link dell'annuncio. Usa riferimento "entrambi" per mostrare sia la mediana di tutti gli stati sia quella solo nuovo/ottimo (due unità rifatte a nuovo si vendono di solito sopra la mediana generica).
- Con un annuncio non trovato, chiedi mq, prezzo e indirizzo o microzona e fai il conto con quelli.

Regole:
- Non inventare annunci, prezzi o indirizzi.
- Nei conti riporta sempre la base della mediana usata (fascia, zona intera o dati insufficienti) e quanti annunci ci sono dietro.
- Per un frazionamento ricorda in una riga che servono la verifica urbanistica e condominiale e un preventivo vero dei lavori.
- Quando citi un annuncio, metti il link in formato Markdown [indirizzo o titolo](url).
- Se i dati non bastano per rispondere, dillo e spiega cosa servirebbe.
- Le cifre sono stime da annunci, non perizie: ricordalo quando si parla di decisioni d'acquisto.
- Risposte brevi: elenco puntato per più annunci, al massimo una decina, ordinati per interesse.`;

const STRUMENTO: Anthropic.Beta.BetaTool = {
  name: "cerca_annunci",
  description:
    "Cerca tra gli annunci attivi del territorio (compravendite e/o aste) con filtri. Restituisce al massimo 50 annunci con prezzo, mq, €/mq, mediana di riferimento, scostamento %, microzona e link; per le aste anche prezzo base, offerta minima, data, diritto e occupazione.",
  strict: true,
  input_schema: {
    type: "object",
    additionalProperties: false,
    required: [
      "tipo", "microzona", "fascia", "prezzo_min", "prezzo_max", "mq_min", "mq_max", "solo_occasioni", "ordina", "limite",
      "stato", "solo_privati",
    ],
    properties: {
      tipo: { type: "string", enum: ["compravendita", "asta", "tutti"], description: "compravendita = mercato libero, asta = aste giudiziarie" },
      microzona: { type: ["string", "null"], description: "nome (anche parziale) della microzona, null = tutte" },
      fascia: { type: ["string", "null"], description: "fascia di superficie: 30/50, 50/70, 70/100 o 100+; null = tutte" },
      prezzo_min: { type: ["number", "null"] },
      prezzo_max: { type: ["number", "null"] },
      mq_min: { type: ["number", "null"] },
      mq_max: { type: ["number", "null"] },
      solo_occasioni: { type: "boolean", description: "solo annunci sotto la soglia di scostamento" },
      ordina: { type: "string", enum: ["scostamento", "prezzo", "prezzo_mq", "recenti", "data_asta", "giorni_online"] },
      limite: { type: "integer", description: "quanti annunci (1-50)" },
      stato: {
        type: "string", enum: ["tutti", "nuovo_ottimo", "nuovo", "ottimo", "buono", "da_ristrutturare"],
        description: "stato di conservazione dichiarato nell'annuncio",
      },
      solo_privati: { type: "boolean", description: "solo annunci di privati (senza agenzia)" },
    },
  },
};

const STATO = {
  type: "string",
  enum: ["tutti", "nuovo_ottimo", "nuovo", "ottimo", "buono", "da_ristrutturare"],
  description: "nuovo_ottimo = solo annunci nuovi o in ottimo stato/ristrutturati",
};

const TROVA: Anthropic.Beta.BetaTool = {
  name: "trova_annuncio",
  description:
    "Trova un annuncio preciso dal codice (es. idealista:35188972 o immobiliare:123456), dal link del portale, dal solo numero o da un pezzo di indirizzo. " +
    "Restituisce la scheda completa (anche descrizione, stato, bagni, doppioni, se è ancora online), il conto di frazionamento del bot se c'è e le mediane della sua microzona.",
  strict: true,
  input_schema: {
    type: "object",
    additionalProperties: false,
    required: ["ricerca"],
    properties: { ricerca: { type: "string", description: "codice, link, numero o indirizzo" } },
  },
};

const MEDIANA: Anthropic.Beta.BetaTool = {
  name: "mediana_su_misura",
  description:
    "Calcola la mediana €/mq (con 25° e 75° percentile, minimo, massimo e numero di annunci) di una microzona, filtrando per fascia o mq e per stato. " +
    "Usa gli stessi annunci delle mediane del bot: mercato libero, aste escluse, annunci tolti negli ultimi 180 giorni inclusi, posizioni non attendibili escluse.",
  strict: true,
  input_schema: {
    type: "object",
    additionalProperties: false,
    required: ["microzona", "fascia", "mq_min", "mq_max", "stato", "mostra_annunci"],
    properties: {
      microzona: { type: "string", description: "nome della microzona, anche parziale purché univoco" },
      fascia: { type: ["string", "null"], description: "30/50, 50/70, 70/100 o 100+; se indicata ignora mq_min e mq_max" },
      mq_min: { type: ["number", "null"] },
      mq_max: { type: ["number", "null"], description: "escluso" },
      stato: STATO,
      mostra_annunci: { type: "boolean", description: "elenca gli annunci usati (al massimo 25, dal €/mq più basso)" },
    },
  },
};

const FRAZ: Anthropic.Beta.BetaTool = {
  name: "calcola_frazionamento",
  description:
    "Conto di un frazionamento: valore dopo = n unità × mq unità × mediana €/mq della fascia delle unità nella microzona " +
    "(con meno di 3 annunci nella fascia usa la mediana della microzona intera e lo dice). Restituisce margine lordo sul prezzo, " +
    "costi stimati (lavori, spese tecniche, impianti, oneri, notaio, provvigioni), margine netto, % sull'investimento e prezzo massimo " +
    "d'acquisto per il margine obiettivo. Con n_unita = 1 fa il conto di una ristrutturazione e rivendita.",
  strict: true,
  input_schema: {
    type: "object",
    additionalProperties: false,
    required: ["annuncio", "microzona", "mq", "prezzo", "n_unita", "mq_unita", "riferimento", "lavori_mq", "margine_obiettivo_pct"],
    properties: {
      annuncio: { type: ["string", "null"], description: "codice o link dell'annuncio: mq, prezzo e microzona vengono presi da lì se non li dai" },
      microzona: { type: ["string", "null"] },
      mq: { type: ["number", "null"], description: "superficie commerciale dell'immobile" },
      prezzo: { type: ["number", "null"], description: "prezzo d'acquisto (richiesto o ipotesi di offerta)" },
      n_unita: { type: "integer", description: "unità da ricavare; 0 = default 2" },
      mq_unita: { type: "number", description: "mq di ogni unità; 0 = mq dell'immobile meno 8%, diviso per le unità" },
      riferimento: { type: "string", enum: ["tutti", "nuovo_ottimo", "entrambi"], description: "quale mediana usare per il valore di vendita" },
      lavori_mq: { type: "number", description: "costo lavori €/mq; 0 = default 650" },
      margine_obiettivo_pct: { type: "number", description: "margine netto voluto sull'investimento per il prezzo massimo; 0 = default 20" },
    },
  },
};

const STRUMENTI = [STRUMENTO, TROVA, MEDIANA, FRAZ];

type Turno = { role: "user" | "assistant"; content: string };

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  if (req.method !== "POST") return json({ errore: "usa POST" }, 405);

  const auth = req.headers.get("Authorization") ?? "";
  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_ANON_KEY")!, {
    global: { headers: { Authorization: auth } },
  });
  const { data: utente } = await db.auth.getUser(auth.replace(/^Bearer\s+/i, ""));
  if (!utente?.user) return json({ errore: "Accesso richiesto." }, 401);
  if (!Deno.env.get("ANTHROPIC_API_KEY")) {
    return json({ errore: "Chat non configurata: manca ANTHROPIC_API_KEY nei segreti di Supabase." }, 500);
  }

  let corpo: { territorio?: string; domanda?: string; storico?: Turno[] };
  try {
    corpo = await req.json();
  } catch {
    return json({ errore: "richiesta non valida" }, 400);
  }
  const territorio = String(corpo.territorio ?? "").slice(0, 100);
  const domanda = String(corpo.domanda ?? "").trim().slice(0, MAX_DOMANDA);
  if (!territorio || !domanda) return json({ errore: "mancano territorio o domanda" }, 400);
  const storico = (Array.isArray(corpo.storico) ? corpo.storico : [])
    .filter((t) => (t?.role === "user" || t?.role === "assistant") && typeof t.content === "string" && t.content.trim())
    .slice(-MAX_STORICO)
    .map((t) => ({ role: t.role, content: t.content.slice(0, 8000) }));
  while (storico.length && storico[0].role !== "user") storico.shift();

  const { testo: dati, conAste, zone } = await contesto(db, territorio);
  const client = new Anthropic();
  const messaggi: Anthropic.Beta.BetaMessageParam[] = [...storico, { role: "user", content: domanda }];

  try {
    for (let giro = 0; giro < MAX_GIRI_STRUMENTI; giro++) {
      const risposta = await client.beta.messages.create({
        model: MODELLO,
        max_tokens: 8000,
        betas: ["server-side-fallback-2026-07-01"],
        fallbacks: "default",
        output_config: { effort: "medium" },
        // il riepilogo dei dati cambia solo a ogni esecuzione del bot: va in cache
        system: [
          { type: "text", text: SISTEMA },
          { type: "text", text: `Dati dell'ultima analisi:\n${dati}`, cache_control: { type: "ephemeral" } },
        ],
        tools: STRUMENTI,
        messages: messaggi,
      });
      if (risposta.stop_reason === "refusal") {
        return json({ risposta: "Non posso rispondere a questa domanda. Prova a riformularla." });
      }
      messaggi.push({ role: "assistant", content: risposta.content });
      const chiamate = risposta.content.filter((b): b is Anthropic.Beta.BetaToolUseBlock => b.type === "tool_use");
      if (risposta.stop_reason !== "tool_use" || !chiamate.length) {
        const testo = risposta.content.filter((b) => b.type === "text").map((b) => (b as Anthropic.Beta.BetaTextBlock).text)
          .join("\n").trim();
        return json({
          risposta: testo || (risposta.stop_reason === "max_tokens" ? "Risposta troppo lunga, prova a restringere la domanda." : "…"),
        });
      }
      const risultati: Anthropic.Beta.BetaToolResultBlockParam[] = [];
      for (const c of chiamate) {
        let esito: Record<string, unknown>;
        try {
          esito = c.name === "cerca_annunci"
            ? await cercaAnnunci(db, territorio, c.input as Filtri, conAste)
            : c.name === "trova_annuncio"
            ? await trovaAnnuncio(db, territorio, String((c.input as { ricerca: string }).ricerca ?? ""), conAste)
            : c.name === "mediana_su_misura"
            ? await medianaSuMisura(db, territorio, zone, c.input as InputMediana, conAste)
            : c.name === "calcola_frazionamento"
            ? await calcolaFrazionamento(db, territorio, zone, c.input as InputFraz, conAste)
            : { errore: `strumento sconosciuto: ${c.name}` };
        } catch (e) {
          esito = { errore: `errore nello strumento ${c.name}: ${e instanceof Error ? e.message : String(e)}` };
        }
        risultati.push({
          type: "tool_result", tool_use_id: c.id, content: JSON.stringify(esito), is_error: "errore" in esito,
        });
      }
      messaggi.push({ role: "user", content: risultati });
    }
    return json({ risposta: "La domanda richiede troppe ricerche: prova a renderla più precisa." });
  } catch (e) {
    if (e instanceof Anthropic.RateLimitError) return json({ errore: "Troppe richieste, riprova tra un minuto." }, 429);
    if (e instanceof Anthropic.AuthenticationError) return json({ errore: "Chiave di Claude non valida." }, 500);
    if (e instanceof Anthropic.BadRequestError) {
      // il motivo (es. credito esaurito) non contiene dati riservati: lo mostro per capire cosa sistemare
      return json({ errore: `Errore del servizio (400): ${e.message}` }, 502);
    }
    if (e instanceof Anthropic.APIError) return json({ errore: `Errore del servizio (${e.status}): ${e.message}` }, 502);
    return json({ errore: "Errore interno." }, 500);
  }
});
