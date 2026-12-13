# Avvisi email dei portali

Immobiliare, Idealista e Casa.it bloccano il bot, ma mandano volentieri le email "nuovi annunci per la tua
ricerca". Il bot legge ogni mattina quelle email da una casella dedicata e mette gli annunci nell'archivio
e sul sito. Gratis, tutti i giorni, nessun blocco.

## 1. La casella che legge il bot (10 minuti, una volta sola)

Va bene la tua Gmail di sempre: il bot scarica **solo** le email che arrivano da Immobiliare, Idealista e
Casa.it, le altre non le apre. (Se preferisci, puoi usare una Gmail nuova solo per il bot.)

1. Attiva la **verifica in due passaggi**: myaccount.google.com → Sicurezza → Verifica in due passaggi
   (se è già attiva, salta).
2. Crea una **password per le app**: myaccount.google.com/apppasswords → nome "bot immobili" → Crea.
   Google mostra 16 lettere: copiale (servono al punto 3). Si può revocare quando vuoi dalla stessa pagina.

Da sapere: la password per le app apre tutta la casella. Resta chiusa nei segreti di GitHub e il codice legge
solo le email dei portali, ma se vuoi tenere la posta del tutto separata usa una Gmail dedicata e, nella tua,
un filtro che le **inoltra** gli avvisi.

Facoltativo: in Gmail un filtro che mette gli avvisi sotto un'etichetta (es. "Avvisi portali") e la variabile
di GitHub `SCOUT_EMAIL_CARTELLA` con quel nome: il bot legge solo quell'etichetta.

## 2. Le ricerche salvate sui portali

Su ognuno dei tre portali, **entra con la Gmail del punto 1** (se avevi già ricerche salvate con
avvisi spenti, basta riattivarli e controllare che i comuni ci siano tutti), poi:

- Cerca: **Vendita**, **Case/Residenziale**, Verona e i comuni dell'hinterland che segui
  (aggiungi più comuni, oppure disegna l'area sulla mappa). Nessun altro filtro: il resto lo fa il bot.
- Premi **Salva ricerca** e attiva l'avviso via email. Se il portale lo permette scegli
  **"appena pubblicati"** (immediato): le email giornaliere a volte mostrano solo i primi annunci.
- Se un portale non accetta tutti i comuni insieme, fai 2-3 ricerche: il bot le legge tutte.

## 3. Dire al bot quale casella leggere

GitHub → progetto → Settings → Secrets and variables → Actions → New repository secret:

- `SCOUT_EMAIL_UTENTE` = l'indirizzo della Gmail
- `SCOUT_EMAIL_PASSWORD` = le 16 lettere della password per le app

Fatto. Per provare subito: Actions → Bot immobili → Run workflow → "solo avvisi email dei portali (gratis)".
Nella pagina del giro compare il riquadro **Avvisi email dei portali** con quante email e quanti annunci.

## Cosa sapere

- Il bot non cancella, non sposta e non segna come lette le email; ricorda da solo quelle già lette.
- Un annuncio già in archivio (codice uguale a quello di Apify) non si duplica: si aggiorna il prezzo e
  si registrano i ribassi.
- Le email danno solo prezzo, mq, locali e zona/via: niente descrizione, piano o posizione precisa. Questi
  annunci hanno la segnalazione "dati dall'avviso email (scheda incompleta)"; quelli senza via non hanno
  microzona finché il giro Apify non porta la scheda completa.
- Gli annunci di comuni che il bot non segue (scritti in `hinterland.comuni` di config.yaml) restano fuori.
- Altri provider (Outlook, Libero...): stesso procedimento; se serve, il server IMAP si scrive nella
  variabile di GitHub `SCOUT_EMAIL_SERVER`.
