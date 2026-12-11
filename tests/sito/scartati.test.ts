// Test di "Nascondi scartati" (web/src/lib/valutazioni.ts): quali annunci il team ha scartato.
// Si lancia da tests/test_sito_operazione.py con Node 22.6+ (--experimental-strip-types).
import { test } from "node:test";
import assert from "node:assert/strict";
import { uidScartati } from "../../web/src/lib/valutazioni.ts";
import type { Valutazione } from "../../web/src/lib/types.ts";

const v = (uid: string, stato: Valutazione["stato"], aggiornato: string, nota: string | null = null): Valutazione =>
  ({ uid, user_id: "u", user_email: "loris@esempio.it", stato, nota, aggiornato });

test("conta solo l'ultimo stato scelto dal team", () => {
  const s = uidScartati([
    v("a", "scartato", "2026-12-01"),
    v("b", "scartato", "2026-12-01"), v("b", "interessante", "2026-12-05"),  // ripescato: non è più scartato
    v("c", "interessante", "2026-12-01"), v("c", "scartato", "2026-12-05"),  // scartato dopo
    v("d", null, "2026-12-06", "solo una nota"),
  ]);
  assert.deepEqual([...s].sort(), ["a", "c"]);
});

test("una nota scritta dopo non toglie lo scarto", () => {
  const s = uidScartati([v("a", "scartato", "2026-12-01"), v("a", null, "2026-12-03", "troppo caro")]);
  assert.ok(s.has("a"));
});
