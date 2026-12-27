"""
Bloco 1 · Clima — chuva já ocorrida nas 15 praças (INPE/CPTEC, produto MERGE).

O MERGE junta satélite e pluviômetros num grid diário de ~10 km, desde 1998.
Foi a fonte diária que mais acertou contra as estações do INMET (2015–2026),
inclusive nos períodos de 10+ dias sem chuva. O "dia" dele vai das 9h da
véspera às 9h da data (12 UTC a 12 UTC).

Os milímetros ficam guardados em dados/chuva_merge/{ano}.csv (uma linha por
dia, uma coluna por praça). Cada rodada só baixa os dias que faltam e confere
de novo os últimos, que o INPE pode revisar.

Uso (baixa o que faltar e mostra o resumo por praça):
    python scripts/fetch_chuva_merge.py
"""
import csv
import glob
import os
import statistics
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

URL = "https://ftp.cptec.inpe.br/modelos/tempo/MERGE/GPM/DAILY/{d:%Y/%m}/MERGE_CPTEC_{d:%Y%m%d}.grib2"
DADOS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dados", "chuva_merge")
INICIO = date(1998, 4, 1)
PRIMEIRA_SAFRA = 1998      # safra 1998/99
REVISAR_DIAS = 5           # baixa de novo os últimos dias já guardados

SECO_MM = 2                # dia com menos que isso conta como sem chuva
VERANICO_DIAS = 10
NORMAL_MINIMO_MM = 30      # abaixo disso (época seca) a % não quer dizer nada
MESES_VERANICO = (11, 12, 1, 2, 3)
# a maior sequência sem chuva é contada a partir do plantio, até 31/mar
PLANTIO_PADRAO = (10, 20)
PLANTIO = {"balsas_ma": (11, 1), "lem_ba": (11, 1), "palmas_to": (11, 1)}


# ---- armazenamento ----

def carregar(ids):
    """{date: {praca_id: mm}} com tudo o que está guardado."""
    dias = {}
    for caminho in sorted(glob.glob(os.path.join(DADOS_DIR, "*.csv"))):
        with open(caminho, newline="", encoding="utf-8") as f:
            for linha in csv.DictReader(f):
                dias[date.fromisoformat(linha["data"])] = {i: float(linha[i]) for i in ids if linha.get(i)}
    return dias


def salvar(dias, ids, anos):
    os.makedirs(DADOS_DIR, exist_ok=True)
    for ano in anos:
        with open(os.path.join(DADOS_DIR, f"{ano}.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["data", *ids])
            for d in sorted(x for x in dias if x.year == ano):
                w.writerow([d.isoformat(), *(f"{dias[d][i]:g}" if i in dias[d] else "" for i in ids)])


def _baixar_dia(d, pracas):
    # import aqui: as contas (e o teste delas) não dependem do rasterio
    from rasterio.io import MemoryFile
    erro = None
    for tentativa in range(3):
        try:
            with urllib.request.urlopen(URL.format(d=d), timeout=30) as resp:
                conteudo = resp.read()
            with MemoryFile(conteudo) as mem, mem.open() as grib:
                valores = [float(v[0]) for v in grib.sample([(p["lon"], p["lat"]) for p in pracas], indexes=1)]
            if any(not 0 <= v < 1000 for v in valores):
                raise ValueError(f"valor fora do possível: {valores}")
            return {p["id"]: round(v, 2) for p, v in zip(pracas, valores)}
        except Exception as e:
            erro = e
            if getattr(e, "code", None) == 404:   # ainda não publicado
                break
            time.sleep(2 * (tentativa + 1))
    print(f"[MERGE] {d:%d/%m/%Y} indisponível: {erro}")
    return None


def atualizar(pracas, hoje=None):
    """Baixa os dias que faltam e devolve {date: {praca_id: mm}}."""
    hoje = hoje or datetime.now(timezone.utc).date()
    ids = [p["id"] for p in pracas]
    dias = carregar(ids)
    todos = [INICIO + timedelta(i) for i in range((hoje - INICIO).days + 1)]
    faltam = [d for d in todos if len(dias.get(d, {})) < len(ids) or (hoje - d).days < REVISAR_DIAS]
    with ThreadPoolExecutor(5) as ex:
        novos = {d: v for d, v in zip(faltam, ex.map(lambda d: _baixar_dia(d, pracas), faltam)) if v}
    dias.update(novos)
    if novos:
        salvar(dias, ids, {d.year for d in novos})
    if not dias:
        raise RuntimeError("nenhum dia do MERGE disponível")
    print(f"[MERGE] {len(novos)} dia(s) baixado(s); chuva medida até {max(dias):%d/%m/%Y}")
    return dias


# ---- contas ----

def _data(ano, mes, dia):
    return date(ano, mes, min(dia, 28) if mes == 2 else dia)


def _intervalo(a, b):
    return [a + timedelta(i) for i in range((b - a).days + 1)]


def _soma(serie, a, b):
    """mm entre a e b (inclusive); None se faltar mais de 5% dos dias."""
    ds = _intervalo(a, b)
    vals = [serie[d] for d in ds if d in serie]
    return sum(vals) if len(vals) >= 0.95 * len(ds) else None


def _secas(serie, a, b):
    """Sequências de dias sem chuva entre a e b. Dia sem dado interrompe."""
    out, atual = [], []
    for d in _intervalo(a, b):
        if d in serie and serie[d] < SECO_MM:
            atual.append(d)
        elif atual:
            out.append(atual)
            atual = []
    return out + [atual] if atual else out


def _maior_seca(serie, a, b):
    return max((len(s) for s in _secas(serie, a, b)), default=0)


def _compara(serie, inicio, fim, safras):
    """
    Chuva de inicio a fim contra o mesmo período das safras anteriores.
    `safras` são os anos em que cada safra passada começou (outubro).
    """
    ano = safra_de(fim)
    passadas = []
    for s in safras:
        a = _data(inicio.year - ano + s, inicio.month, inicio.day)
        b = _data(fim.year - ano + s, fim.month, fim.day)
        v = _soma(serie, a, b)
        if v is not None:
            passadas.append(v)
    mm = _soma(serie, inicio, fim)
    if mm is None or not passadas:
        return None
    normal = statistics.mean(passadas)
    com_pct = normal >= NORMAL_MINIMO_MM
    extremo = None
    if com_pct:
        extremo = "menor" if mm < min(passadas) else "maior" if mm > max(passadas) else None
    return {"mm": round(mm), "normal": round(normal),
            "dif": round((mm / normal - 1) * 100) if com_pct else None, "extremo": extremo}


def safra_de(d):
    """Ano em que começa a safra (1º/out) a que o dia pertence."""
    return d.year if d.month >= 10 else d.year - 1


def resumo_praca(serie, praca_id):
    """`serie` = {date: mm} de uma praça. Devolve o que a página mostra dela."""
    fim = max(serie)
    ano = safra_de(fim)
    safras = range(PRIMEIRA_SAFRA, ano)
    mes, dia = PLANTIO.get(praca_id, PLANTIO_PADRAO)

    agora = 0
    while serie.get(fim - timedelta(agora), SECO_MM) < SECO_MM:
        agora += 1

    seca = None
    limite = min(fim, date(ano + 1, 3, 31))
    if limite >= date(ano, mes, dia):
        passadas = [_maior_seca(serie, date(s, mes, dia), _data(limite.year - ano + s, limite.month, limite.day))
                    for s in safras]
        seca = {"desde": f"{dia}{'º' if dia == 1 else ''}/{'out' if mes == 10 else 'nov'}",
                "dias": _maior_seca(serie, date(ano, mes, dia), limite),
                "normal": round(statistics.median(passadas))}

    # em quantas safras houve veranico com a maior parte dele dentro do mês
    por_mes = {m: 0 for m in MESES_VERANICO}
    jan_fev = 0
    for s in safras:
        longas = [x for x in _secas(serie, date(s, 10, 15), date(s + 1, 3, 31)) if len(x) >= VERANICO_DIAS]
        for m in MESES_VERANICO:
            por_mes[m] += any(sum(d.month == m for d in x) > VERANICO_DIAS / 2 for x in longas)
        jan_fev += _maior_seca(serie, date(s + 1, 1, 1), date(s + 1, 2, 28)) >= VERANICO_DIAS

    return {
        "d30": _compara(serie, fim - timedelta(29), fim, safras),
        "safra": _compara(serie, date(ano, 10, 1), fim, safras),
        "agora": agora, "seca": seca,
        "veranico": [por_mes[m] for m in MESES_VERANICO], "jan_fev": jan_fev,
    }


def serie_de(dias, praca_id):
    return {d: v[praca_id] for d, v in dias.items() if praca_id in v}


def resumo(dias, pracas):
    fim = max(dias)
    return {
        "ate": fim.isoformat(), "safras": safra_de(fim) - PRIMEIRA_SAFRA, "desde": PRIMEIRA_SAFRA,
        "pracas": [{"id": p["id"], "nome": p["nome"], **resumo_praca(serie_de(dias, p["id"]), p["id"])} for p in pracas],
    }


def normal_semanal(serie, mes, dia):
    """
    Média de chuva por semana da safra (semana 1 começa em dia/mês), só com
    safras completas. Mesmo formato que o gráfico já usava.
    """
    fim = max(serie)
    somas = {}
    s = PRIMEIRA_SAFRA
    while date(s + 1, mes, dia) - timedelta(1) <= fim:
        inicio = date(s, mes, dia)
        for semana in range(1, 53):
            v = _soma(serie, inicio + timedelta(7 * (semana - 1)), inicio + timedelta(7 * semana - 1))
            if v is not None:
                somas.setdefault(semana, []).append(v)
        s += 1
    return {"rotulo": f"{s - PRIMEIRA_SAFRA} safras",
            "por_semana": {str(k): round(statistics.mean(v), 1) for k, v in somas.items()}}


if __name__ == "__main__":
    from fetch_clima_mapa import PRACAS
    r = resumo(atualizar(PRACAS), PRACAS)
    print(r["ate"], r["safras"], "safras")
    for p in r["pracas"]:
        print(p)
