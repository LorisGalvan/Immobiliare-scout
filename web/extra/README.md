Pagine statiche copiate così come sono nel sito pubblicato (vedi `.github/workflows/sito.yml`).

- `padova/` – negozi e uffici in vendita da privati a Padova e hinterland, per un cliente.
  Ogni mattina il giro gratuito (`python -m scout padova`, codice in `scout/padova.py`) rilegge Subito,
  aggiorna nuovi/ribassi/usciti in `data/padova/stato.json` e riscrive il blocco `DATI` della pagina.
  I dati sono cifrati con la chiave pubblica `data/padova/chiave_pubblica.pem`; la chiave privata è
  nella pagina, cifrata con la password (PBKDF2 + AES-GCM). La password non è nel repository e il bot
  non ne ha bisogno. Il blocco `PORTALI` (Idealista e Immobiliare.it, giro Apify del 17/12/2026) è fisso.
