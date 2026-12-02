"""Diagnosi Apify: legge esecuzioni e schemi di input senza avviare nulla."""
import json

from scout import apify_diagnosi


class R:
    def __init__(self, data=None, text=""):
        self._d, self.text = data, text

    def json(self):
        return self._d


def test_schema_ed_esecuzione(monkeypatch):
    schema = {"required": ["searchUrls"], "properties": {
        "searchUrls": {"type": "array", "title": "URL", "editor": "stringList", "items": {"type": "string"}},
        "maxItems": {"type": "integer", "default": 100}}}
    risposte = {
        "/acts/memo23~subito": {"data": {"taggedBuilds": {"latest": {"buildId": "B1"}}}},
        "/actor-builds/B1": {"data": {"inputSchema": json.dumps(schema)}},
        "/actor-runs/RUN1": {"data": {"status": "SUCCEEDED", "usageTotalUsd": 0.03, "stats": {"itemCount": 25},
                                      "defaultKeyValueStoreId": "KV",
                                      "defaultDatasetId": "DS"}},
        "/datasets/DS/items": [{"urn": "id:ad:1", "features": {"/price": "150.000 €"}}],
        "/key-value-stores/KV/records/INPUT": {"startUrls": [{"url": "u"}], "proxyConfiguration": {}},
    }
    monkeypatch.setattr(apify_diagnosi, "_get", lambda s, p, **k: R(risposte.get(p), "riga 1\nfine pagine"))
    out = "\n".join(apify_diagnosi.diagnosi("tok", ["memo23/subito", "RUN1"]))
    assert "* searchUrls (array)" in out and "stringList" in out and "maxItems (integer)" in out
    assert "stato SUCCEEDED" in out and '"startUrls"' in out and "proxyConfiguration" not in out
    assert "fine pagine" in out and "riga 1 del risultato" in out and "150.000" in out
