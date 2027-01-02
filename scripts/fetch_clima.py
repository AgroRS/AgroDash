"""
Bloco 1 · Clima — atualiza RONI_SERIES e RONI_EPISODES a partir do NOAA CPC.

Desde fev/2026 a NOAA passou a usar o RONI (Relative Oceanic Niño Index)
como índice operacional pra classificar El Niño/La Niña, no lugar do ONI
clássico — o RONI subtrai a anomalia média da TSM tropical (30S-30N) da
anomalia da região Niño 3.4 antes de medir, o que corrige o viés de
aquecimento global de longo prazo que vinha inflando o ONI nos últimos
anos (ex.: no evento atual, SON/2026 marca +2,73°C em ONI mas +2,15°C em
RONI). A série é reescalada pra ter a mesma variância/amplitude do ONI
clássico, então o limiar de ±0,5°C pra El Niño/La Niña fraco continua
valendo do mesmo jeito. Os arquivos clássicos de ONI continuam sendo
publicados pela NOAA, mas não são mais o índice operacional.

Fonte pública, sem necessidade de chave de API:
https://www.cpc.ncep.noaa.gov/data/indices/RONI.ascii.txt
(nome do arquivo é case-sensitive — "roni.ascii.txt" em minúsculo dá 404)

Formato do arquivo (texto simples, colunas separadas por espaço, SEM a
coluna TOTAL que o oni.ascii.txt tem):
    SEAS   YR  ANOM
    DJF  1950 -1.19
    JFM  1950 -1.08
    ...

As temporadas futuras (forecast=true, linha tracejada) são um cálculo nosso:
o valor esperado de cada trimestre segundo as chances por força que a NOAA
publica todo mês (NOAA_PROB_URL). Se essa página falhar, ficam as anteriores.

RONI_EPISODES é recalculado deste mesmo arquivo aplicando a mesma regra
que a NOAA usa pra classificar um episódio: 5 ou mais temporadas móveis
de 3 meses CONSECUTIVAS (overlapping) com anomalia >= +0.5°C (El Niño) ou
<= -0.5°C (La Niña). Isso substitui a tabela antiga baseada em picos de
ONI clássico — os picos (e em alguns casos até o início/fim de episódios
fracos) mudam de valor ao trocar pra RONI, então a tabela "Maiores
El Niño/La Niña" precisa ser recomputada, não só os valores do gráfico.
"""
import re
import sys

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from inject_utils import load_html, save_html, replace_const, extract_const

NOAA_URL = "https://www.cpc.ncep.noaa.gov/data/indices/RONI.ascii.txt"
# chance oficial de cada força nos próximos 9 trimestres; sai na 2ª quinta-feira do mês
NOAA_PROB_URL = "https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/enso/roni/strengths/"
# do boletim em texto só usamos as datas (a de emissão e a do próximo)
NOAA_BOLETIM_URL = "https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/enso_advisory/ensodisc.shtml"
MESES_EN = ["January", "February", "March", "April", "May", "June", "July", "August",
            "September", "October", "November", "December"]

SEASON_TO_MONTH = {
    "DJF": 1, "JFM": 2, "FMA": 3, "MAM": 4, "AMJ": 5, "MJJ": 6,
    "JJA": 7, "JAS": 8, "ASO": 9, "SON": 10, "OND": 11, "NDJ": 12,
}


def fetch_roni_real_data():
    resp = requests.get(NOAA_URL, timeout=30)
    resp.raise_for_status()
    lines = resp.text.strip().split("\n")
    records = []
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 3:
            continue
        season, year, anom = parts[0], int(parts[1]), float(parts[2])
        records.append({
            "year": year,
            "month": SEASON_TO_MONTH[season],
            "season": season,
            "roni": round(anom, 2),
            "forecast": False,
        })
    return records


def compute_episodes(series, min_run=5, threshold=0.5):
    """Aplica a regra da NOAA: >=5 temporadas consecutivas (overlapping)
    com anomalia acima/abaixo do limiar = 1 episódio. Só usa dado real
    (forecast=false), em ordem cronológica. Retorna lista ordenada pelo
    |pico| decrescente, igual ao formato antigo de ONI_EPISODES."""
    real = [r for r in series if not r.get("forecast")]
    real.sort(key=lambda r: (r["year"], r["month"]))

    episodes = []
    i = 0
    n = len(real)
    while i < n:
        v = real[i]["roni"]
        if v >= threshold:
            kind = "nino"
        elif v <= -threshold:
            kind = "nina"
        else:
            i += 1
            continue
        j = i
        while j < n and (
            (kind == "nino" and real[j]["roni"] >= threshold)
            or (kind == "nina" and real[j]["roni"] <= -threshold)
        ):
            j += 1
        run = real[i:j]
        if len(run) >= min_run:
            if kind == "nino":
                peak_rec = max(run, key=lambda r: r["roni"])
            else:
                peak_rec = min(run, key=lambda r: r["roni"])
            episodes.append({
                "type": kind,
                "start": f"{run[0]['season']} {run[0]['year']}",
                "end": f"{run[-1]['season']} {run[-1]['year']}",
                "peak": round(peak_rec["roni"], 1),
                "peak_at": f"{peak_rec['season']} {peak_rec['year']}",
            })
        i = j

    episodes.sort(key=lambda e: abs(e["peak"]), reverse=True)
    return episodes


def parse_probabilidades(pagina: str) -> dict:
    """
    Tabela "ENSO Strength Probabilities" da NOAA. Cada linha é um trimestre
    com 9 chances (%), da La Niña muito forte à El Niño muito forte, com a
    neutralidade no meio. Levanta erro se o formato mudar.
    """
    tabela = BeautifulSoup(pagina, "html.parser").find("table", id="probabilities-table")
    legenda = tabela.caption.get_text() if tabela and tabela.caption else ""
    m = re.search(r"for ([A-Z][a-z]+) (\d{4})", legenda)
    if not m:
        raise ValueError(f"tabela de probabilidades não reconhecida: {legenda!r}")
    mes = MESES_EN.index(m.group(1)) + 1
    ano = int(m.group(2))

    limites = [re.sub(r"[^\d.]+", " ", th.get_text()).split() for th in tabela.find_all("th", scope="col")[1:]]
    esperado = [["2.0"], ["1.5", "2.0"], ["1.0", "1.5"], ["0.5", "1.0"], ["0.5", "0.5"],
                ["0.5", "1.0"], ["1.0", "1.5"], ["1.5", "2.0"], ["2.0"]]
    if limites != esperado:
        raise ValueError(f"faixas de força mudaram: {limites}")

    linhas = []
    for tr in tabela.find_all("tr")[1:]:
        sigla = tr.th.get_text(" ").split()[0]
        chances = [int(td.get_text()) for td in tr.find_all("td")]
        if len(chances) != 9 or not 97 <= sum(chances) <= 103:
            raise ValueError(f"linha {sigla} inválida: {chances}")
        # o ano do trimestre é o do mês central, que fica perto do mês do boletim
        central = SEASON_TO_MONTH[sigla]
        if not linhas:
            ano += (central - mes < -6) - (central - mes > 6)
        elif central == 1:
            ano += 1
        linhas.append({"season": sigla, "year": ano, "p": chances})
    if len(linhas) < 6:
        raise ValueError(f"só {len(linhas)} trimestres na tabela")
    return {"boletim": f"{m.group(2)}-{mes:02d}", "linhas": linhas}


# valor que representa cada uma das 9 faixas: o meio dela (nas pontas, 0,25 além do limite)
MEIO_DA_FAIXA = [-2.25, -1.75, -1.25, -0.75, 0, 0.75, 1.25, 1.75, 2.25]


def projecao(prob: dict, real: list) -> list:
    """
    Trimestres depois do último medido, com a média das faixas ponderada pelas
    chances. Trimestre entre o medido e a tabela é ligado em linha reta.
    """
    pos = lambda r: r["year"] * 12 + SEASON_TO_MONTH[r["season"]] - 1
    siglas = {m: s for s, m in SEASON_TO_MONTH.items()}
    ultimo = max(real, key=pos)
    p0, v0 = pos(ultimo), ultimo["roni"]
    pontos = {}
    for linha in prob["linhas"]:
        p1 = pos(linha)
        if p1 <= p0:
            continue
        v1 = sum(c * m for c, m in zip(linha["p"], MEIO_DA_FAIXA)) / sum(linha["p"])
        for p in range(p0 + 1, p1 + 1):
            pontos[p] = v0 + (v1 - v0) * (p - p0) / (p1 - p0)
        p0, v0 = p1, v1
    return [{"year": p // 12, "month": p % 12 + 1, "season": siglas[p % 12 + 1],
             "roni": round(v, 2), "forecast": True} for p, v in sorted(pontos.items())]


def parse_datas_boletim(pagina: str) -> dict:
    texto = " ".join(BeautifulSoup(pagina, "html.parser").get_text(" ").split())
    dia = r"(\d{1,2}) (" + "|".join(MESES_EN) + r") (\d{4})"
    iso = lambda m: f"{m.group(3)}-{MESES_EN.index(m.group(2)) + 1:02d}-{int(m.group(1)):02d}" if m else None
    return {"emissao": iso(re.search(r"issued by CLIMATE PREDICTION CENTER\S* " + dia, texto)),
            "proxima": iso(re.search(r"scheduled for " + dia, texto))}


def fetch_datas_boletim() -> dict:
    try:
        resp = requests.get(NOAA_BOLETIM_URL, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        return parse_datas_boletim(resp.text)
    except Exception as e:
        print(f"[clima] datas do boletim indisponíveis: {e}")
        return {}


def fetch_probabilidades() -> dict:
    resp = requests.get(NOAA_PROB_URL, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    resp.raise_for_status()
    resp.encoding = "utf-8"
    return parse_probabilidades(resp.text)


def update_html(html_path: str) -> str:
    html = load_html(html_path)

    real_data = fetch_roni_real_data()
    real_keys = {(r["year"], r["season"]) for r in real_data}

    try:
        prob = fetch_probabilidades()
        futuros = projecao(prob, real_data)
        html = replace_const(html, "ENSO_PROB", {**prob, **fetch_datas_boletim()})
        print(f"[clima] chances por força: boletim {prob['boletim']}")
    except Exception as e:
        print(f"[clima] chances por força FALHOU (mantém as anteriores): {e}")
        futuros = [r for r in extract_const(html, "RONI_SERIES")
                   if r.get("forecast") and (r["year"], r["season"]) not in real_keys]

    merged = real_data + futuros
    merged.sort(key=lambda r: (r["year"], r["month"]))

    episodes = compute_episodes(merged)

    html = replace_const(html, "RONI_SERIES", merged)
    html = replace_const(html, "RONI_EPISODES", episodes)
    return html


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "../members/mig7lpqvfqpa36k5v3u8rc98/index.html"
    new_html = update_html(path)
    save_html(path, new_html)
    print(f"[clima] RONI_SERIES / RONI_EPISODES atualizados em {path}")
