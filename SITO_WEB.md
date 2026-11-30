# Sito web Scout Immobili — messa online

![Panoramica (modalità demo)](docs/anteprima_panoramica.png)
![Microzona (modalità demo)](docs/anteprima_microzona.png)

Il sito permette a tutto il team di consultare occasioni, microzone, mappa, frazionabili e ribassi
da browser o telefono, con login, e di segnare lo stato di ogni annuncio (da vedere, interessante,
visitato, in trattativa, scartato) con note condivise.

```
PC del bot (Python)  ──scrive──▶  Supabase (database + login + report Excel)  ◀──legge──  Sito (Netlify)
   python -m scout run              chiave service_role (segreta)                chiave anon (pubblica) + login
```

- Il **bot** gira su un solo PC (connessione di casa/ufficio: i portali bloccano i server cloud) e a ogni
  esecuzione pubblica i risultati su Supabase.
- Il **sito** è statico (nessun server da gestire) e legge da Supabase solo dopo il login.
- Solo le persone **invitate** possono entrare: la registrazione libera è disattivata.

Costo: piani gratuiti di Supabase e Netlify sono sufficienti.

---

## 1. Supabase (10 minuti)

1. Vai su [supabase.com](https://supabase.com) → *New project*. Regione consigliata: **Central EU (Frankfurt)**.
   Annota la password del database (non serve al bot, ma tienila).
2. **SQL Editor** → *New query* → incolla tutto il contenuto di [`supabase/schema.sql`](supabase/schema.sql) → **Run**.
   Crea tabelle, permessi (solo utenti autenticati) e lo spazio "report" per gli Excel.
   Se il database esiste già, esegui invece le migrazioni che mancano, in ordine
   (`supabase/migrazione_00X_*.sql`): la **003** aggiunge le colonne delle aste giudiziarie.
3. **Authentication → Sign In / Providers**: lascia attivo *Email*, e **disattiva "Allow new users to sign up"**.
4. **Project Settings → API**: copia
   - *Project URL* (es. `https://abcd1234.supabase.co`)
   - chiave **anon / publishable** → per il sito (è pubblica, protetta dal login)
   - chiave **service_role / secret** → solo per il PC del bot. **Non metterla mai nel sito né su GitHub.**

## 2. Bot: pubblicare i dati

Sul PC che esegue il bot, nel file `config.local.yaml` (non viene caricato su GitHub):

```yaml
supabase:
  attivo: true
  url: "https://abcd1234.supabase.co"
  service_key: "eyJ...service_role..."
```

Poi:

```bash
python -m scout analizza      # oppure: python -m scout run
```

Il messaggio "Risultati pubblicati sul sito (Supabase)" conferma l'invio. Ogni esecuzione aggiorna zone,
annunci, storico prezzi, mediane, frazionabili e carica l'Excel del giorno (scaricabile dalla Panoramica).
Per più territori basta eseguire il bot con ciascun config (`-c config_sgl.yaml`): nel sito compare il selettore.

## 3. Netlify: mettere online il sito

1. [app.netlify.com](https://app.netlify.com) → *Add new site* → *Import an existing project* → GitHub →
   scegli `Immobiliare-scout`. Le impostazioni di build sono già nel file `netlify.toml`.
2. *Site configuration → Environment variables* → aggiungi:
   - `VITE_SUPABASE_URL` = Project URL
   - `VITE_SUPABASE_ANON_KEY` = chiave anon
3. *Deploys → Trigger deploy*. Otterrai un indirizzo tipo `https://scout-immobili.netlify.app`
   (rinominabile, o collegabile a un tuo dominio).
4. Torna su Supabase → **Authentication → URL Configuration**: imposta *Site URL* con l'indirizzo Netlify
   e aggiungilo anche in *Redirect URLs*. Serve perché i link degli inviti portino al sito.

A ogni `git push` sul ramo `main` Netlify ripubblica il sito da solo.

> **In alternativa: GitHub Pages** (nessun altro account). Il workflow è già pronto in
> `.github/workflows/sito.yml`. Serve un repository pubblico oppure GitHub Pro per i privati. Una tantum:
> *Settings → Pages → Source: GitHub Actions*, poi *Settings → Secrets and variables → Actions → Variables →
> New variable* `VITE_SUPABASE_ANON_KEY` = chiave publishable. Indirizzo del sito:
> `https://lorisgalvan.github.io/Immobiliare-scout/` (da inserire in Supabase → URL Configuration).
>
> In alternativa a Netlify va bene anche Vercel o Cloudflare Pages: cartella `web`, comando
> `npm run build`, cartella di output `dist`, stesse due variabili.

## 4. Invitare il team

> **Prima di invitare** controlla che in Supabase → *Authentication → URL Configuration* il *Site URL* sia
> l'indirizzo del sito (`https://lorisgalvan.github.io/Immobiliare-scout/`) e non `http://localhost:3000`:
> altrimenti il link dell'email apre "localhost – connessione negata". In quel caso salva l'indirizzo giusto,
> elimina l'utente e rimanda l'invito.

Supabase → **Authentication → Users → Add user → Send invitation**, una email per persona.
Chi riceve l'invito clicca il link, arriva sul sito e sceglie la password. Da quel momento entra con email e password.
Per togliere l'accesso: elimina l'utente dalla stessa pagina.

## 5. Provare il sito sul proprio PC

```bash
cd web
npm install
npm run dev            # http://localhost:5173
```

Senza `web/.env.local` il sito parte in **modalità DEMO** con annunci simulati nelle microzone reali
(`web/public/demo.json`, rigenerabile con `python scripts/genera_demo.py`). Per usare i dati veri copia
`web/.env.example` in `web/.env.local` e inserisci URL e chiave anon.

Il file demo contiene i poligoni delle tue microzone: quando il sito è collegato a Supabase **non** viene
pubblicato (la build lo esclude automaticamente).

## 6. Chat "Chiedi ai dati" (facoltativa)

Il pulsante in basso a destra del sito apre una chat che risponde alle domande sui risultati
(occasioni, mediane, aste, frazionabili) usando Claude. La chiave di Claude resta su Supabase, mai nel sito.

1. Crea una chiave su [console.anthropic.com](https://console.anthropic.com) (*API Keys*) e imposta un limite di spesa mensile.
2. Installa la [Supabase CLI](https://supabase.com/docs/guides/cli), poi dalla cartella del progetto:
   ```bash
   supabase login
   supabase link --project-ref <id-del-progetto>        # lo trovi nell'URL di Supabase
   supabase secrets set ANTHROPIC_API_KEY=sk-ant-...
   supabase functions deploy chiedi
   ```
3. Fatto: la chat funziona solo per gli utenti che hanno fatto il login. Costo indicativo: pochi centesimi a domanda.
4. Aggiornamenti automatici (consigliato): crea un token su
   [supabase.com/dashboard/account/tokens](https://supabase.com/dashboard/account/tokens) e salvalo su GitHub in
   *Settings → Secrets and variables → Actions* come segreto `SUPABASE_ACCESS_TOKEN`. Da quel momento ogni modifica
   alla chat unita su `main` viene pubblicata da sola (workflow *Aggiorna chat*, che si può lanciare anche a mano).

Cosa sa fare la chat, oltre a cercare annunci con i filtri:
- **trovare un annuncio preciso** dal codice (`idealista:35188972`), dal link o da un pezzo di indirizzo, anche se non è più online o è il doppione di un altro;
- **mediane su misura**: per microzona, fascia o mq precisi, solo nuovo/ottimo (o altro stato), con l'elenco degli annunci usati;
- **trovare la microzona di un indirizzo** (mappa OpenStreetMap) con gli annunci in vendita entro 300 m;
- **leggere un link esterno** (es. un portale che il bot non segue) per ricavare prezzo, mq, piano e stato;
- **conto del frazionamento** (o di una ristrutturazione e rivendita con 1 unità): valore delle unità, margine lordo, costi stimati,
  margine netto e prezzo massimo da offrire. I costi di default sono quelli di `config.yaml → frazionamento`
  (copiati in `supabase/functions/chiedi/calcoli.ts`: se li cambi, cambiali in tutti e due).

## Sicurezza in breve

| Cosa | Dove sta | Chi la vede |
|---|---|---|
| chiave `service_role` | solo `config.local.yaml` sul PC del bot | nessun altro |
| chiave `anon` | variabili Netlify / dentro il sito | chiunque, ma senza login non legge nulla (policy RLS) |
| dati annunci, zone, mediane | Supabase | solo utenti invitati e loggati |
| valutazioni e note | Supabase | tutti gli utenti del team; ognuno modifica solo le proprie |
