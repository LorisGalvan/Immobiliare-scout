# Telefono del negozio come uscita internet del bot

Immobiliare, Idealista e Casa.it rifiutano i computer di GitHub (403 anche con un browser vero, prova
dell'11/12/2026). Un telefono Android sempre acceso sul Wi-Fi del negozio fa da *exit node* Tailscale:
solo le pagine di quei portali passano dal telefono, il resto del giro resta su GitHub.

Guida passo passo (non tecnica): https://claude.ai/artifact/T2AXZqRaSGrLWy4h4sbPpL

In breve:
1. Account gratuito su tailscale.com.
2. App Tailscale sul telefono, stesso account, "Run as exit node", batteria "Senza restrizioni".
3. Pagina Machines di Tailscale: sul telefono "Edit route settings" > "Use as exit node", e "Disable key expiry".
4. Pagina Keys: "Generate auth key" riutilizzabile, effimera, 90 giorni; in GitHub il segreto `TAILSCALE_AUTHKEY`.
5. Actions > Bot immobili > Run workflow > "prova telefono del negozio (gratis, 1 pagina per portale)".

Se ci sono più telefoni come uscita, la variabile GitHub `TELEFONO_NOME` sceglie quale (nome in Tailscale).

Come funziona nel giro (`.github/workflows/bot.yml`, `scout/telefono.py`):
- il giro entra nella rete Tailscale con rete "in un processo" e un proxy locale `localhost:1056`;
  sceglie il telefono, lo imposta come uscita e controlla che l'indirizzo visto da internet cambi;
- `SCOUT_PROXY_TELEFONO` arriva al bot, che apre quei portali con il browser attraverso il proxy,
  senza immagini e caratteri, con pause di 10-20 secondi;
- ogni giorno solo le prime 3 pagine di ogni ricerca (`telefono.pagine_per_ricerca`), al massimo
  80 pagine per portale (`telefono.max_pagine_sito`): elenco parziale, nessun annuncio segnato come sparito;
- se qualcosa non va, quei portali si saltano e il motivo finisce nel riepilogo del giro.
- Wikicasa non ha ancora un lettore diretto: resta nel giro a pagamento.

## Esito della prova (12/12/2026)
Il collegamento funziona (il traffico esce dal telefono), ma tutti e tre i portali rifiutano comunque il
browser automatico: Immobiliare e Casa.it con DataDome (captcha), Idealista con Cloudflare. Il blocco
riguarda il browser automatico, non solo l'indirizzo. Il bot non aggira questi filtri, quindi il giro di
ogni giorno è tornato a Subito + aste; la prova manuale resta disponibile.
