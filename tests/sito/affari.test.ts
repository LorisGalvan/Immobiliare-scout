import { test } from "node:test";
import assert from "node:assert/strict";
import { generateKeyPairSync } from "node:crypto";
import { apri, cifra, scegli } from "../../scripts/affari.ts";

const oggi = new Date("2027-01-01T12:00:00Z");
const casa = (uid: string, x = {}): any => ({ uid, attivo: true, tipo_vendita: "compravendita", scostamento_pct: -20, prezzo: 1, mq: 1,
  piano: "1", ascensore: null, titolo: uid, descrizione: "", privato: false, giorni_online: 5, ribasso_pct: 0, flags: [], url: "", last_seen: "2027-01-01", ...x });

test("i più trattabili salgono; fuori scartati, aste, sconti sospetti e piani alti senza ascensore", () => {
  const l = [casa("normale", { scostamento_pct: -22 }), casa("privato", { privato: true }), casa("poco", { scostamento_pct: -10 }),
    casa("errore", { scostamento_pct: -70 }), casa("alto", { piano: "4", ascensore: false, scostamento_pct: -35 }),
    casa("asta", { tipo_vendita: "asta", scostamento_pct: -35 }), casa("scartato", { scostamento_pct: -35 }),
    casa("vecchio", { last_seen: "2026-12-09", scostamento_pct: -35 }), casa("capannone", { titolo: "Capannone in Via Roma", scostamento_pct: -35 }),
    casa("villona", { mq: 600, scostamento_pct: -35 }), casa("reddito", { flags: ["testo: 'a reddito'"], scostamento_pct: -35 })];
  assert.deepEqual(scegli(l, new Set(["scartato"]), 10, oggi).map((a) => a.uid), ["privato", "normale"]);
  assert.equal(scegli(l, new Set(), 1, oggi).length, 1);
});

test("il blocco cifrato si apre solo con la chiave privata, anche dentro un log", () => {
  const { publicKey, privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
  const pub = publicKey.export({ type: "spki", format: "pem" }) as string;
  const priv = privateKey.export({ type: "pkcs8", format: "pem" }) as string;
  const riga = cifra({ affari: ["via Roma è qui"] }, pub);
  assert.ok(!riga.includes("Roma"));
  assert.deepEqual(apri(`2027-01-01T06:00:00Z ${riga}\nfine`, priv), { affari: ["via Roma è qui"] });
  const altra = generateKeyPairSync("rsa", { modulusLength: 2048 }).privateKey.export({ type: "pkcs8", format: "pem" }) as string;
  assert.throws(() => apri(riga, altra));
});
