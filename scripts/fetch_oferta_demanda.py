"""
Bloco 3 · Oferta & Demanda — atualiza CROPS (soja/milho/algodão) a partir
da API oficial do USDA/FAS PSD (Production, Supply and Distribution).

Validado com chamada real (via GitHub Actions) em 2026-08-10:
- Host/autenticação corretos: https://api.fas.usda.gov/api, header
  "X-Api-Key" (não "API_KEY" e não apps.fas.usda.gov/PSDOnlineDataServices
  — essa API legada foi descontinuada e responde 403 "Bad API Key" mesmo
  com uma chave válida).
- Endpoint por commodity/ano: /api/psd/commodity/{code}/world/year/{year}
  — devolve todos os atributos de uma vez (não um por chamada).
- Nomes de atributo não vêm na resposta (só attributeId numérico); o
  mapeamento id -> nome vem de /api/psd/commodityAttributes.
- Códigos de commodity confirmados contra dados reais: soja=2222000,
  milho=0440000 (o zero à esquerda é obrigatório — sem ele a API responde
  404), algodao=2631000.

Cobertura: safras fechadas e safra corrente, mundo e países, tudo em Mt
(o algodão vem da API em mil fardos de 480 lb e é convertido). O preço médio
da safra vem do NASS (safras fechadas) e do WASDE (projeção da corrente).

Colunas da safra corrente: `cur2` = relatório mais recente, `cur` = o
anterior que o site já tinha gravado. A API só devolve o relatório vigente,
então a comparação mensal vem da rolagem cur2 -> cur a cada relatório novo.
Na virada da safra `cur` fica null até sair o segundo relatório.

Estrutura esperada de CROPS (ver index.html, bloco b3):
    CROPS = {
      "soja": {
        "years": [...], "cur": "..." | null, "cur2": "...",
        "world": {ano: {"beg","prod","cons","end"}},
        "prodCountry": {ano: {"Brasil","EUA","Argentina","China","Outros"}},
        "endCountry": {ano: {"Brasil","EUA","Argentina","China"}},
        "top5Importers": {...}, "topCrush": {...}, "price": {...}, ...
      },
      "milho": {...}, "algodao": {...}
    }
"""
import datetime
import os
import re
import sys
import time
import requests

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from inject_utils import load_html, save_html, replace_const, extract_const

PSD_API_KEY = os.environ.get("USDA_PSD_API_KEY")
PSD_BASE = "https://api.fas.usda.gov/api"

COMMODITY_CODES = {
    "soja": "2222000",     # Oilseed, Soybean
    "milho": "0440000",    # Corn
    "algodao": "2631000",  # Cotton
}

ATTR_NAMES = {
    "beg": ["Beginning Stocks"],
    "prod": ["Production"],
    # o algodão não publica "Domestic Consumption" — o mesmo conceito vem
    # como "Domestic Use" (confirmado listando todos os atributos reais que
    # a API devolve pra commodity 2631000; soja/milho usam "Domestic
    # Consumption" normalmente). Por isso cada chave aceita uma lista de
    # nomes alternativos, e usa o primeiro que a commodity realmente tiver.
    "cons": ["Domestic Consumption", "Domestic Use"],
    "end": ["Ending Stocks"],
}

# mil toneladas (soja/milho) ou mil fardos de 480 lb (algodão) -> Mt
UNIT_TO_MT = {"soja": 0.001, "milho": 0.001, "algodao": 0.001 * 0.2177243376}

COUNTRY_CODES = {"Brasil": "BR", "EUA": "US", "Argentina": "AR", "China": "CH", "Índia": "IN"}
TOP_IMPORTERS = {
    "soja": ["CH", "E4", "AR", "MX", "EG"],
    "milho": ["MX", "E4", "JA", "VM", "EG"],
    "algodao": ["VM", "BG", "CH", "IN", "TU"],
}
TOP_CRUSH = {
    "soja": ("Crush", ["CH", "US", "BR", "AR", "E4"]),
    "milho": ("FSI Consumption", ["US", "CH", "BR", "MX", "E4"]),
}

NASS_BASE = "https://quickstats.nass.usda.gov/api/api_GET/"
NASS_PRICE = {
    "soja": ("SOYBEANS - PRICE RECEIVED, MEASURED IN $ / BU", 1),
    "milho": ("CORN, GRAIN - PRICE RECEIVED, MEASURED IN $ / BU", 1),
    "algodao": ("COTTON, UPLAND - PRICE RECEIVED, MEASURED IN $ / LB", 100),
}
WASDE_URL = "https://www.usda.gov/oce/commodity/wasde/wasde{mm}{yy}.txt"
# título da tabela no WASDE e faixa plausível do preço (barra erro de leitura)
WASDE_PRICE = {
    "soja": ("U.S. Soybeans and Products Supply and Use", 4, 30),
    "milho": ("U.S. Feed Grain and Corn Supply and Use", 1.5, 15),
    "algodao": ("U.S. Cotton Supply and Use", 30, 250),
}
MESES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
N_CLOSED = 7

HEADERS = {"X-Api-Key": PSD_API_KEY, "Accept": "application/json"} if PSD_API_KEY else {}


def _get_with_retry(url: str, tries: int = 5, timeout: int = 60):
    """A api.fas.usda.gov tem se mostrado instável (timeouts e respostas
    vazias intermitentes) — retry com backoff evita que uma falha passageira
    derrube a atualização inteira."""
    last_err = None
    for attempt in range(tries):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=timeout)
            if resp.status_code == 200 and resp.text.strip():
                return resp
            last_err = RuntimeError(f"status={resp.status_code} body={resp.text[:200]!r}")
        except requests.exceptions.RequestException as e:
            last_err = e
        if attempt < tries - 1:
            time.sleep(5 * (attempt + 1))
    raise last_err


def fetch_attribute_map() -> dict:
    """attributeId -> attributeName, válido para todos os commodities."""
    resp = _get_with_retry(f"{PSD_BASE}/psd/commodityAttributes")
    return {row["attributeId"]: row["attributeName"] for row in resp.json()}


def season_label(year: int) -> str:
    return f"{year}/{(year + 1) % 100:02d}"


def fetch_rows(code: str, scope: str, year: int) -> list:
    return _get_with_retry(f"{PSD_BASE}/psd/commodity/{code}/{scope}/year/{year}").json()


def fetch_season(crop: str, year: int, attr_map: dict) -> dict:
    """Balanço de uma safra, em Mt: mundo, países e agregados."""
    code, factor = COMMODITY_CODES[crop], UNIT_TO_MT[crop]
    world_rows = fetch_rows(code, "world", year)
    world_raw = {attr_map[r["attributeId"]].strip(): r["value"] for r in world_rows}
    world = {}
    for key, names in ATTR_NAMES.items():
        value = next((world_raw[n] for n in names if world_raw.get(n) is not None), None)
        if value is None:
            raise RuntimeError(f"{crop} {year}: atributo {names} ausente no balanço mundial")
        world[key] = round(value * factor, 3)

    by_country = {}
    for r in fetch_rows(code, "country/all", year):
        by_country.setdefault(r["countryCode"], {})[attr_map[r["attributeId"]].strip()] = r["value"]

    def total(attr, codes):
        return round(sum(by_country[c][attr] for c in codes) * factor, 2)

    crush = TOP_CRUSH.get(crop)
    return {
        "release": max((int(r["calendarYear"]), int(r["month"])) for r in world_rows),
        "world": world,
        "by_country": by_country,
        "top5Importers": total("Imports", TOP_IMPORTERS[crop]),
        "topCrush": total(*crush) if crush else None,
    }


def country_split(crop: str, season: dict, labels: list):
    factor = UNIT_TO_MT[crop]
    names = [n for n in labels if n != "Outros"]
    prod = {n: round(season["by_country"][COUNTRY_CODES[n]]["Production"] * factor, 3) for n in names}
    prod["Outros"] = round(season["world"]["prod"] - sum(prod.values()), 3)
    end = {n: round(season["by_country"][COUNTRY_CODES[n]]["Ending Stocks"] * factor, 3) for n in names}
    return prod, end


def fetch_closed_prices(crop: str) -> dict:
    desc, mult = NASS_PRICE[crop]
    resp = requests.get(NASS_BASE, timeout=30, params={
        "key": os.environ["NASS_API_KEY"], "format": "JSON", "source_desc": "SURVEY",
        "short_desc": desc, "agg_level_desc": "NATIONAL", "freq_desc": "ANNUAL",
        "reference_period_desc": "MARKETING YEAR", "year__GE": 2015,
    })
    if not resp.ok:  # a URL carrega a chave: não deixar vazar no log
        raise RuntimeError(f"NASS (preço) respondeu {resp.status_code}")
    return {season_label(int(r["year"])): round(float(r["Value"]) * mult, 2)
            for r in resp.json()["data"]}


def parse_wasde_price(text: str, crop: str):
    """Preço médio projetado: última coluna de 'Avg. Farm Price' na tabela
    da cultura (colunas: 2 safras, mês anterior, mês atual)."""
    title, low, high = WASDE_PRICE[crop]
    start = text.index(title)
    # o espaçamento do rótulo varia entre tabelas ("Avg.FarmPrice ($/bu)")
    row = re.search(r"Avg\.\s*Farm\s*Price[^\n]*", text[start:start + 4000])
    chunk = row.group(0) if row else ""
    values = [float(v) for v in re.findall(r"(?<![\d/])\d+\.\d+", chunk)][:4]
    if len(values) != 4 or not all(low <= v <= high for v in values):
        raise RuntimeError(f"WASDE: preço de {crop} não reconhecido em {chunk!r}")
    return values[3]


def fetch_wasde(release) -> str:
    year, month = release
    resp = requests.get(WASDE_URL.format(mm=f"{month:02d}", yy=f"{year % 100:02d}"),
                        headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    resp.raise_for_status()
    return resp.text


def find_current_year(crop: str) -> int:
    """Ano inicial da safra corrente: o mais novo já publicado no PSD."""
    this_year = datetime.date.today().year
    rows = fetch_rows(COMMODITY_CODES[crop], "world", this_year)
    return this_year if rows and any(r["value"] for r in rows) else this_year - 1


def roll_columns(data: dict, season: str, release) -> None:
    """Reposiciona cur/cur2 quando há relatório (ou safra) novo."""
    year, month = release
    new_key = f"{MESES[month - 1]}/{season[2:4]}-{season[5:]}"
    old_cur, old_cur2 = data["cur"], data["cur2"]
    if new_key == old_cur2:
        return
    same_season = old_cur2.split("/")[1] == new_key.split("/")[1]
    keep = old_cur2 if same_season else None
    for field in ("world", "prodCountry", "endCountry", "top5Importers", "topCrush", "price", "colDisplay"):
        if data.get(field):
            for key in (old_cur, old_cur2):
                if key and key != keep:
                    data[field].pop(key, None)
    data["cur"], data["cur2"] = keep, new_key
    data["colDisplay"][new_key] = f"{MESES[month - 1]}/{year % 100:02d}"


def update_crop(crop: str, data: dict, attr_map: dict, wasde_cache: dict) -> None:
    cur_year = find_current_year(crop)
    closed = list(range(cur_year - N_CLOSED, cur_year))
    seasons = {y: fetch_season(crop, y, attr_map) for y in closed + [cur_year]}
    release = seasons[cur_year]["release"]
    roll_columns(data, season_label(cur_year), release)

    for old in set(data["years"]) - {season_label(y) for y in closed}:
        for field in ("world", "prodCountry", "endCountry", "top5Importers", "topCrush", "price", "colDisplay"):
            if data.get(field):
                data[field].pop(old, None)
    data["years"] = [season_label(y) for y in closed]
    data["season"] = season_label(cur_year)

    prices = fetch_closed_prices(crop)
    for y, s in seasons.items():
        col = data["cur2"] if y == cur_year else season_label(y)
        data["colDisplay"].setdefault(col, col)
        data["world"][col] = s["world"]
        data["prodCountry"][col], data["endCountry"][col] = country_split(crop, s, data["rowLabels"])
        data["top5Importers"][col] = s["top5Importers"]
        if data.get("topCrush"):
            data["topCrush"][col] = s["topCrush"]
        if y != cur_year:
            data["price"][col] = prices.get(col, data["price"].get(col))

    # sem o WASDE o preço fica vazio ("n/d"), nunca repetindo o do mês anterior
    try:
        if release not in wasde_cache:
            wasde_cache[release] = fetch_wasde(release)
        data["price"][data["cur2"]] = parse_wasde_price(wasde_cache[release], crop)
    except Exception as e:
        print(f"[oferta_demanda] preço projetado de {crop} indisponível: {e}")
        data["price"].setdefault(data["cur2"], None)


def update_html(html_path: str) -> str:
    if not PSD_API_KEY:
        raise RuntimeError(
            "USDA_PSD_API_KEY não encontrada nas variáveis de ambiente. "
            "Cadastre uma chave grátis em https://apps.fas.usda.gov/opendataweb/home "
            "e configure como Secret no GitHub (ver README)."
        )

    html = load_html(html_path)
    crops = extract_const(html, "CROPS")
    attr_map = fetch_attribute_map()
    wasde_cache = {}
    for crop in COMMODITY_CODES:
        update_crop(crop, crops[crop], attr_map, wasde_cache)
        d = crops[crop]
        print(f"[oferta_demanda] {crop}: {d['cur']} -> {d['cur2']} {d['world'][d['cur2']]} preço={d['price'][d['cur2']]}")
    return replace_const(html, "CROPS", crops)


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "../members/mig7lpqvfqpa36k5v3u8rc98/index.html"
    save_html(path, update_html(path))
