"""Diagnosi gratuita di Apify: non avvia nulla, legge soltanto.

- per un'esecuzione già fatta (id del run): stato, risultati, costo, input ricevuto e la coda del log
  dell'actor (per capire perché si è fermato presto);
- per un actor (``utente/nome``): i campi di input che accetta, presi dal suo schema (per capire
  cosa vuole quando l'avvio fallisce con "Input is not valid").
"""
from __future__ import annotations

import json
import logging

import requests

from .scrapers.apify_immobiliare import API

log = logging.getLogger(__name__)


def _get(s: requests.Session, path: str, **kw):
    r = s.get(f"{API}{path}", timeout=60, **kw)
    r.raise_for_status()
    return r


def esecuzione(s: requests.Session, run_id: str, righe_log: int = 80) -> list[str]:
    run = _get(s, f"/actor-runs/{run_id}").json()["data"]
    out = [f"=== esecuzione {run_id}: stato {run.get('status')} ({run.get('statusMessage') or ''})",
           f"    inizio {run.get('startedAt')}  fine {run.get('finishedAt')}  costo {run.get('usageTotalUsd')} $",
           f"    risultati: {(run.get('stats') or {}).get('itemCount') or run.get('chargedEventCounts')}"]
    try:
        inp = _get(s, f"/key-value-stores/{run['defaultKeyValueStoreId']}/records/INPUT").json()
        inp.pop("proxyConfiguration", None)
        out.append("    input: " + json.dumps(inp, ensure_ascii=False)[:1500])
    except (requests.RequestException, ValueError, KeyError) as e:
        out.append(f"    input non leggibile ({e})")
    try:
        righe = _get(s, f"/datasets/{run['defaultDatasetId']}/items",
                     params={"clean": "true", "format": "json", "limit": 2}).json()
        for i, r in enumerate(righe or [], 1):
            out.append(f"    riga {i} del risultato: " + json.dumps(r, ensure_ascii=False)[:3000])
    except (requests.RequestException, ValueError, KeyError) as e:
        out.append(f"    righe non leggibili ({e})")
    try:
        testo = _get(s, f"/actor-runs/{run_id}/log").text.splitlines()
        out.append(f"    ultime {min(righe_log, len(testo))} righe del log dell'actor:")
        out += ["      " + r[:300] for r in testo[-righe_log:]]
    except requests.RequestException as e:
        out.append(f"    log non leggibile ({e})")
    return out


def schema_input(s: requests.Session, attore: str) -> list[str]:
    act = _get(s, f"/acts/{attore.replace('/', '~')}").json()["data"]
    build_id = ((act.get("taggedBuilds") or {}).get("latest") or {}).get("buildId")
    if not build_id:
        return [f"=== {attore}: nessuna build 'latest'"]
    build = _get(s, f"/actor-builds/{build_id}").json()["data"]
    schema = build.get("inputSchema") or (build.get("actorDefinition") or {}).get("input") or {}
    if isinstance(schema, str):
        schema = json.loads(schema)
    obbl = set(schema.get("required") or [])
    out = [f"=== {attore}: campi di input (* = obbligatorio)",
           "    prezzo: " + json.dumps(act.get("pricingInfos", [])[-1:] or act.get("currentPricingInfo"), ensure_ascii=False)[:2500],
           "    statistiche: " + json.dumps(act.get("stats"), ensure_ascii=False)[:1500]]
    for nome, p in (schema.get("properties") or {}).items():
        extra = {k: p[k] for k in ("editor", "default", "prefill", "example", "enum") if k in p}
        out.append(f"    {'*' if nome in obbl else ' '} {nome} ({p.get('type')}) {p.get('title', '')} "
                   f"{json.dumps(extra, ensure_ascii=False)[:400]}")
        if p.get("items"):
            out.append(f"        elementi: {json.dumps(p['items'], ensure_ascii=False)[:300]}")
    return out


def cerca(s: requests.Session, testo: str) -> list[str]:
    """Actor dello store Apify che corrispondono a ``testo``: utenti, esecuzioni riuscite/fallite negli
    ultimi 30 giorni, prezzo e voto (per scegliere uno scraper senza provarlo a pagamento)."""
    r = _get(s, "/store", params={"search": testo, "limit": 30}).json()["data"]["items"]
    out = [f"=== store Apify: '{testo}' ({len(r)} actor)"]
    for a in r:
        st = a.get("stats") or {}
        run30 = st.get("publicActorRunStats30Days") or {}
        tot = sum(v for k, v in run30.items() if isinstance(v, int) and k != "TOTAL") or run30.get("TOTAL")
        ok = run30.get("SUCCEEDED")
        perc = f"{ok / tot * 100:.0f}%" if ok is not None and tot else "?"
        prezzo = a.get("currentPricingInfo") or {}
        out.append(f"  {a.get('username')}/{a.get('name')} | utenti 30gg {st.get('totalUsers30Days')} | "
                   f"esecuzioni 30gg {json.dumps(run30)} (riuscite {perc}) | voto {a.get('actorReviewRating')} "
                   f"({a.get('actorReviewCount')} recensioni) | prezzo {json.dumps(prezzo, ensure_ascii=False)[:300]} | "
                   f"modificato {a.get('modifiedAt') or st.get('lastRunStartedAt')}")
    return out


def diagnosi(tok: str, voci: list[str]) -> list[str]:
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {tok}"
    out = []
    for v in voci:
        try:
            if v.startswith("cerca:"):
                out += cerca(s, v[6:])
            else:
                out += schema_input(s, v) if "/" in v else esecuzione(s, v)
        except (requests.RequestException, ValueError, KeyError) as e:
            out.append(f"=== {v}: non leggibile ({e})")
    return out
