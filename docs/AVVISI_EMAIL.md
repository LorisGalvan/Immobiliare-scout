# Avvisi email dei portali

Immobiliare, Idealista e Casa.it bloccano il bot, ma mandano volentieri le email "nuovi annunci per la tua
ricerca". Il bot legge ogni mattina quelle email da una casella dedicata e mette gli annunci nell'archivio
e sul sito. Gratis, tutti i giorni, nessun blocco.

## 1. Una casella Gmail solo per il bot (10 minuti, una volta sola)

1. Crea un account Gmail nuovo, solo per gli avvisi (così la tua posta non c'entra).
2. Attiva la **verifica in due passaggi**: myaccount.google.com → Sicurezza → Verifica in due passaggi.
3. Crea una **password per le app**: myaccount.google.com/apppasswords → nome "bot immobili" → Crea.
   Google mostra 16 lettere: copiale (servono al punto 3).

## 2. Le ricerche salvate sui portali

Su ognuno dei tre portali, **registrati con la Gmail nuova**, poi:

- Cerca: **Vendita**, **Case/Residenziale**, Verona e i comuni dell'hinterland che segui
  (aggiungi più comuni, oppure disegna l'area sulla mappa). Nessun altro filtro: il resto lo fa il bot.
- Premi **Salva ricerca** e attiva l'avviso via email. Se il portale lo permette scegli
  **"appena pubblicati"** (immediato): le email giornaliere a volte mostrano solo i primi annunci.
- Se un portale non accetta tutti i comuni insieme, fai 2-3 ricerche: il bot le legge tutte.

Hai già le ricerche sul tuo account di sempre? In alternativa puoi lasciarle lì e in Gmail creare un filtro
che **inoltra** alla casella del bot le email dei portali.

## 3. Dire al bot quale casella leggere

GitHub → progetto → Settings → Secrets and variables → Actions → New repository secret:

- `SCOUT_EMAIL_UTENTE` = l'indirizzo della Gmail nuova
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
