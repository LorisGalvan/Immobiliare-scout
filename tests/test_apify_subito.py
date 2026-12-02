import yaml

from scout.scrapers import apify_subito


def _cfg():
    return yaml.safe_load(open("config.yaml", encoding="utf-8"))


def test_input_con_url_di_ricerca_per_fascia():
    inp = apify_subito.input_actor(_cfg())
    urls = [u["url"] for u in inp["startUrls"]]
    assert urls and all(u.startswith("https://www.subito.it/annunci-veneto/vendita/") for u in urls)
    assert len(urls) == len(apify_subito.url_ricerca(_cfg())) > 1   # Verona spezzata in fasce
    assert inp["proxyConfiguration"]["apifyProxyCountry"] == "IT"
    assert inp["searchUrls"] == urls                     # campo obbligatorio dell'actor memo23 (elenco di testi)


def test_oggetto_originale_subito():
    r = {"urn": "id:ad:abc:list:612345678", "subject": "Trilocale Borgo Trento", "body": "da ristrutturare",
         "features": {"/price": {"values": [{"key": "150000", "value": "150.000 €"}]},
                      "/size": {"values": [{"key": "85", "value": "85 mq"}]}},
         "advertiser": {"company": False}, "urls": {"default": "https://www.subito.it/x-612345678.htm"}}
    l = apify_subito.a_listing(r)
    assert l.uid == "subito:612345678" and l.prezzo == 150000 and l.mq == 85 and l.privato is True


def test_riga_piatta():
    r = {"url": "https://www.subito.it/appartamenti/quadrilocale-verona-598765432.htm", "title": "Quadrilocale",
         "price": "210.000 €", "size": "110 mq", "rooms": "4", "advertiserType": "Agenzia",
         "advertiser": {"name": "Casa Srl"}, "latitude": 45.44, "longitude": 10.99, "date": "2026-11-20 10:00"}
    l = apify_subito.a_listing(r)
    assert l.uid == "subito:598765432" and l.prezzo == 210000 and l.mq == 110
    assert l.privato is False and l.agenzia == "Casa Srl" and l.locali == 4 and l.lat == 45.44
    assert l.data_pubblicazione == "2026-11-20"


def test_riga_senza_prezzo_scartata():
    assert apify_subito.a_listing({"url": "https://www.subito.it/x-598765432.htm"}) is None


def test_senza_token(monkeypatch):
    monkeypatch.delenv("SCOUT_APIFY_TOKEN", raising=False)
    assert apify_subito.scrape(_cfg()) == ([], False)


def test_riga_memo23_dicembre_2026():
    """Formato reale di memo23/subito-real-estate-scraper (giro del 2/12/2026): urn + features di testi."""
    r = {"type": "listing", "listingId": "666104359", "urn": "id:ad:5ec336f4-194f:list:666104359",
         "title": "Vende nuova costruzione appartamenti", "description": "San Giovanni Lupatoto, garage doppio",
         "price": 320000, "priceRaw": "320000 €", "category": "Appartamenti",
         "features": {"price": "320000 €", "size": "141 mq", "elevator": "Sì", "floor": "Rialzato",
                      "building_condition": "Nuova costruzione", "room": "3", "bathrooms": "2"},
         "town": "San Giovanni Lupatoto", "advertiserIsCompany": False, "advertiserName": None,
         "publishedAt": "2026-12-02 13:03:50",
         "listingUrl": "https://www.subito.it/appartamenti/vende-nuova-costruzione-appartamenti-verona-666104359.htm"}
    l = apify_subito.a_listing(r)
    assert l.uid == "subito:666104359" and l.prezzo == 320000 and l.mq == 141
    assert l.locali == 3 and l.bagni == 2 and l.ascensore is True and l.privato is True
    assert l.data_pubblicazione == "2026-12-02" and l.url.endswith("666104359.htm")
