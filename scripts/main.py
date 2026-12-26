"""Sondagem temporária (só leitura, não altera arquivos) — será removida."""
import json, collections, requests
import fetch_oferta_demanda as o, fetch_eua_condicoes as e

def t(name, fn):
    try:
        print("\n###", name); fn()
    except Exception as x:
        print("ERRO", name, type(x).__name__, str(x)[:200].replace(str(e.NASS_API_KEY), "***"))

def countries():
    r = o._get_with_retry(f"{o.PSD_BASE}/psd/countries").json()
    print([(c.get("countryCode"), c.get("countryName")) for c in r if any(k in c.get("countryName","") for k in ("Brazil","United States","Argentina","China","India","European","Mexico","Egypt","Japan","Vietnam","Bangladesh","Turkey","Korea"))])

def crop(k):
    am = o.fetch_attribute_map()
    for y in (2024, 2025, 2026):
        w = o.fetch_commodity_year(o.COMMODITY_CODES[k], y)
        if y == 2024: print("linha crua:", w[0])
        print(k, y, "world", {am[r["attributeId"]].strip(): r["value"] for r in w}, "mes", {(r.get("calendarYear"), r.get("month")) for r in w})
        c = o._get_with_retry(f"{o.PSD_BASE}/psd/commodity/{o.COMMODITY_CODES[k]}/country/all/year/{y}").json()
        print("  paises", len(c), "meses", collections.Counter((r.get("calendarYear"), r.get("month")) for r in c).most_common(8))
        for code in ("BR","US","AR","CH","IN","E4","MX","EG","JA","VM","BG","TU"):
            print("   ", code, {am[r["attributeId"]].strip()[:22]: r["value"] for r in c if r["countryCode"]==code and am[r["attributeId"]].strip() in ("Production","Ending Stocks","Imports","Crush","FSI Consumption","Domestic Consumption","Domestic Use","Feed Dom. Consumption")})

def nass():
    for com in ("SOYBEANS","CORN"):
        for y in (2003, 2024, 2025, 2026):
            rows = e._nass_get({"source_desc":"SURVEY","sector_desc":"CROPS","commodity_desc":com,"statisticcat_desc":"CONDITION","agg_level_desc":"NATIONAL","freq_desc":"WEEKLY","year":y})
            d = collections.defaultdict(float)
            for r in rows:
                if r["short_desc"].endswith(("PCT GOOD","PCT EXCELLENT")): d[r["week_ending"]] += float(r["Value"])
            print(com, y, len(rows), sorted(d.items()))
    print({r["short_desc"] for r in rows})

def price():
    for com, sd in (("SOYBEANS","SOYBEANS - PRICE RECEIVED, MEASURED IN $ / BU"),("CORN","CORN, GRAIN - PRICE RECEIVED, MEASURED IN $ / BU"),("COTTON","COTTON, UPLAND - PRICE RECEIVED, MEASURED IN $ / LB")):
        rows = e._nass_get({"source_desc":"SURVEY","short_desc":sd,"agg_level_desc":"NATIONAL","freq_desc":"ANNUAL","year__GE":2023})
        print(com, [(r["year"], r["reference_period_desc"], r["Value"], r["load_time"][:10]) for r in rows])

def wasde():
    for u in ("https://www.usda.gov/oce/commodity/wasde/wasde1226.xml","https://www.usda.gov/oce/commodity/wasde/latest.xls","https://www.usda.gov/oce/commodity/wasde/wasde1226.txt"):
        try:
            r = requests.get(u, timeout=20, headers={"User-Agent":"Mozilla/5.0"})
            print(u, r.status_code, r.headers.get("content-type"), len(r.content), r.url)
            if u.endswith(("xml","txt")) and r.ok:
                x=r.text
                for m in ("Avg. Farm Price","avg_farm","Season-average"):
                    i=x.find(m); print(m, i, x[max(0,i-200):i+900] if i>=0 else "")
        except Exception as x: print(u, type(x).__name__)

t("paises", countries)
for k in o.COMMODITY_CODES: t(k, lambda: crop(k))
t("nass", nass); t("preco", price); t("wasde", wasde)
