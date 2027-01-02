"""
Bloco 2 · Condições de lavoura (EUA) — atualiza EUA_CONDITION (Soja/Milho)
e EUA_SUBSOLO a partir do USDA/NASS Quick Stats API.

Fonte oficial, precisa de chave gratuita:
    https://quickstats.nass.usda.gov/api  -> "Request an API Key"

Endpoint: https://quickstats.nass.usda.gov/api/api_GET/

*** ATENÇÃO — ESTE SCRIPT COBRE SÓ A PARTE DOS EUA DO BLOCO 2 ***
A parte do Brasil (Conab) fica em fetch_conab.py.

Lógica dos dados:
- "% bom + excelente" não vem pronto da API — é a SOMA de duas categorias
  separadas: "PCT EXCELLENT" e "PCT GOOD". Isso é buscado e somado aqui.
- Mesma lógica para umidade de subsolo: "PCT ADEQUATE" + "PCT SURPLUS".
- O ano da API é o ano do plantio: 2026 = safra 2026/27.
- Todas as safras do gráfico são rebuscadas a cada rodada, então a virada de
  safra é automática e não há histórico digitado à mão.
- Cada semana é rotulada pelo domingo de referência do levantamento
  (`week_ending`) na safra mais recente; as demais safras entram na semana
  mais próxima (os domingos caem em dias diferentes a cada ano).

Validado com chamada real (via GitHub Actions) em 2026-08-11:
- A consulta de condição (soja/milho) funcionou de primeira — os
  `short_desc` "SOYBEANS - CONDITION, MEASURED IN PCT EXCELLENT" etc.
  estavam corretos.
- A consulta de umidade de subsolo dava 400 Bad Request por três motivos:
  1. `group_desc: "SOIL"` não existe na taxonomia da API (confirmado via
     `/api/get_param_values/?param=group_desc` — a lista não tem nenhum
     valor contendo "SOIL"). Removido.
  2. O `short_desc` usado, "SOIL, MOISTURE, SUBSOIL - PCT ADEQUATE", tinha
     a ordem das palavras errada. O valor real (confirmado via
     `/api/get_param_values/?param=short_desc`) é
     "SOIL, SUBSOIL - MOISTURE, MEASURED IN PCT ADEQUATE" (e "...SURPLUS"
     para a outra categoria).
  3. O erro real e mais importante: `sector_desc: "ENVIRONMENTAL"` está
     errado — a umidade de solo do Crop Progress fica no mesmo setor das
     condições de lavoura, `sector_desc: "CROPS"` (confirmado testando
     várias combinações de parâmetros contra a API real; com
     `sector_desc="CROPS"` + `agg_level_desc="NATIONAL"` a API retornou
     19 linhas para 2026, uma por semana — consistente com o número de
     relatórios semanais já publicados na safra).
"""
import os
import sys
import datetime
import requests

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from inject_utils import load_html, save_html, replace_const, extract_const

NASS_API_KEY = os.environ.get("NASS_API_KEY")
NASS_BASE = "https://quickstats.nass.usda.gov/api/api_GET/"

N_SEASONS = 6
DROUGHT_YEAR = 2003  # referência de ano de seca nos gráficos de condição

CONDITION_ITEMS = {
    "Soja": "SOYBEANS",
    "Milho": "CORN",
}


def _nass_get(params: dict):
    params = {**params, "key": NASS_API_KEY, "format": "JSON"}
    resp = requests.get(NASS_BASE, params=params, timeout=60)
    if not resp.ok:  # a URL carrega a chave: não deixar vazar no log
        raise RuntimeError(f"NASS respondeu {resp.status_code}: {resp.text[:200]}")
    return resp.json().get("data", [])


def season_label(year: int) -> str:
    return f"{year}/{(year + 1) % 100:02d}"


def sum_by_week(rows: list, suffixes: tuple) -> dict:
    """{ano: {domingo (date): soma das categorias}}"""
    out = {}
    for r in rows:
        if r["short_desc"].endswith(suffixes):
            week = datetime.date.fromisoformat(r["week_ending"])
            weeks = out.setdefault(int(r["year"]), {})
            weeks[week] = weeks.get(week, 0) + float(r["Value"])
    return out


def fetch_condition(commodity: str) -> dict:
    rows = _nass_get({
        "source_desc": "SURVEY", "sector_desc": "CROPS", "commodity_desc": commodity,
        "statisticcat_desc": "CONDITION", "agg_level_desc": "NATIONAL",
        "freq_desc": "WEEKLY", "year__GE": DROUGHT_YEAR,
    })
    return sum_by_week(rows, ("PCT GOOD", "PCT EXCELLENT"))


def fetch_subsoil() -> dict:
    rows = []
    for cat in ("ADEQUATE", "SURPLUS"):
        rows += _nass_get({
            "source_desc": "SURVEY", "sector_desc": "CROPS",
            "short_desc": f"SOIL, SUBSOIL - MOISTURE, MEASURED IN PCT {cat}",
            "agg_level_desc": "NATIONAL", "freq_desc": "WEEKLY",
            "year__GE": datetime.date.today().year - N_SEASONS - 1,
        })
    return sum_by_week(rows, ("PCT ADEQUATE", "PCT SURPLUS"))


def build_series(by_year: dict, extra_years: tuple = (), start=(5, 25), end=(11, 30)) -> dict:
    """{safra: [{"week": "DD/MM", "v": n|None}]}, da mais nova à mais antiga,
    todas com os mesmos rótulos de semana (os da safra mais nova)."""
    latest = max(by_year)
    years = [y for y in range(latest, latest - N_SEASONS, -1) if y in by_year]
    years += [y for y in extra_years if y in by_year and y not in years]

    anchor = max(by_year[latest])
    first, last = datetime.date(latest, *start), datetime.date(latest, *end)
    sundays = [anchor + datetime.timedelta(weeks=k) for k in range(-52, 53)]
    sundays = [d for d in sundays if first <= d <= last]

    columns = {}
    for y in years:
        shifted = {(w - datetime.date(y, 1, 1)).days: v for w, v in by_year[y].items()}
        columns[y] = []
        for d in sundays:
            day = (d - datetime.date(latest, 1, 1)).days
            near = [k for k in shifted if abs(k - day) <= 3]
            columns[y].append(shifted[near[0]] if near else None)

    used = [i for i in range(len(sundays)) if any(columns[y][i] is not None for y in years)]
    span = range(used[0], used[-1] + 1)
    return {
        season_label(y): [{"week": sundays[i].strftime("%d/%m"), "v": columns[y][i]} for i in span]
        for y in years
    }


def update_html(html_path: str) -> str:
    if not NASS_API_KEY:
        raise RuntimeError(
            "NASS_API_KEY não encontrada nas variáveis de ambiente. "
            "Cadastre uma chave grátis em https://quickstats.nass.usda.gov/api "
            "e configure como Secret no GitHub (ver README)."
        )

    html = load_html(html_path)
    condition = {
        label: build_series(fetch_condition(commodity), (DROUGHT_YEAR,))
        for label, commodity in CONDITION_ITEMS.items()
    }
    html = replace_const(html, "EUA_CONDITION", condition)
    html = replace_const(html, "EUA_SUBSOLO", build_series(fetch_subsoil()))
    return html


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "../members/mig7lpqvfqpa36k5v3u8rc98/index.html"
    save_html(path, update_html(path))
    print(f"[eua_condicoes] EUA_CONDITION e EUA_SUBSOLO atualizados em {path}")
