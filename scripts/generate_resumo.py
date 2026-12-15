"""
Resumo Executivo · "Leitura da semana" — gera o parágrafo-resumo narrativo a
partir dos dados que os outros fetchers já deixaram gravados no HTML.

Por que um template com números calculados, em vez de tentar reconstruir a
prosa da NOAA/Conab/CFTC palavra por palavra: texto livre de fonte externa
muda de estrutura com frequência e quebra qualquer parser (mesmo problema já
identificado e descartado pra Argentina/BCR). Aqui a "automação" é: sempre os
mesmos 3 parágrafos, com os números e a classificação qualitativa (ex.:
déficit/equilibrado/superávit, abaixo/acima/em linha com a média, percentil
alto/baixo) recalculados a cada rodada a partir de RONI_SERIES, BRA_NATIONAL,
CROPS e DATA — todos já atualizados por fetch_clima/fetch_conab/
fetch_oferta_demanda/fetch_hedge_funds/fetch_prices antes deste script rodar.

Este script deve rodar por último no main.py, depois de todos os outros.
"""
import re
import sys
from datetime import datetime

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from inject_utils import load_html, save_html, extract_const

MESES_ABREV = {
    1: "JAN", 2: "FEV", 3: "MAR", 4: "ABR", 5: "MAI", 6: "JUN",
    7: "JUL", 8: "AGO", 9: "SET", 10: "OUT", 11: "NOV", 12: "DEZ",
}

CROP_DISPLAY = {"soja": "soja", "milho": "milho", "algodao": "algodão"}


def fmt(x, casas=1):
    return f"{x:.{casas}f}".replace(".", ",")


def classify_roni(v):
    kind = "El Niño" if v >= 0 else "La Niña"
    av = abs(v)
    if av < 0.5:
        return "condição neutra"
    if av >= 2.0:
        nivel = "muito forte"
    elif av >= 1.5:
        nivel = "forte"
    elif av >= 1.0:
        nivel = "moderado"
    else:
        nivel = "fraco"
    return f"{kind} {nivel}"


def roni_paragraph_bits(html):
    series = extract_const(html, "RONI_SERIES")
    real = sorted(
        [r for r in series if not r.get("forecast")],
        key=lambda r: (r["year"], r["month"]),
    )
    cur = real[-1]
    prev = real[-2] if len(real) > 1 else None
    if prev is not None and abs(cur["roni"] - prev["roni"]) >= 0.1:
        trend = "intensificando" if cur["roni"] > prev["roni"] else "perdendo força"
    else:
        trend = "estável"
    return cur, classify_roni(cur["roni"]), trend


def harvest_highlight(html, max_items=2):
    bn = extract_const(html, "BRA_NATIONAL")
    candidates = []
    for key, obj in bn.items():
        labels = obj["labels"]
        seasons = sorted(obj["series"].keys())
        cur_season = seasons[-1]
        vals = obj["series"][cur_season]
        idx = None
        for i in range(len(vals) - 1, -1, -1):
            if vals[i] is not None:
                idx = i
                break
        if idx is None:
            continue
        v = vals[idx]
        if not (0 < v < 100):
            continue
        others = []
        for s2, v2 in obj["series"].items():
            if s2 == cur_season:
                continue
            if idx < len(v2) and v2[idx] is not None:
                others.append(v2[idx])
        avg = sum(others[-5:]) / len(others[-5:]) if others else None
        candidates.append({
            "key": key, "season": cur_season, "week": labels[idx],
            "value": v, "avg": avg,
        })
    candidates.sort(key=lambda c: abs(c["value"] - 50))
    return candidates[:max_items]


def harvest_sentence(html):
    picks = harvest_highlight(html)
    if not picks:
        return "No Brasil, não há nenhuma cultura acompanhada em pleno ciclo de plantio/colheita nesta semana."
    clauses = []
    for p in picks:
        crop, stage = p["key"].split("|")
        clause = f"<b>{crop} ({stage.lower()})</b> está em {fmt(p['value'])}%"
        if p["avg"] is not None:
            diff = p["value"] - p["avg"]
            if diff <= -5:
                clause += f", {fmt(abs(diff))} p.p. atrás da média histórica pra mesma semana"
            elif diff >= 5:
                clause += f", {fmt(diff)} p.p. à frente da média histórica pra mesma semana"
            else:
                clause += ", em linha com a média histórica pra mesma semana"
        clauses.append(clause)
    return f"No Brasil, {'; '.join(clauses)}."


def world_balance_paragraph(html):
    crops = extract_const(html, "CROPS")
    status = {}
    cur2 = None
    for name, c in crops.items():
        cur2 = c["cur2"]
        w = c["world"][cur2]
        diff = w["prod"] - w["cons"]
        pct = diff / w["cons"] * 100 if w["cons"] else 0
        if abs(pct) < 0.5:
            s = "equilibrado"
        elif diff < 0:
            s = "déficit"
        else:
            s = "superávit"
        status[name] = s

    deficit = [CROP_DISPLAY[n] for n, s in status.items() if s == "déficit"]
    equilibrado = [CROP_DISPLAY[n] for n, s in status.items() if s == "equilibrado"]
    superavit = [CROP_DISPLAY[n] for n, s in status.items() if s == "superávit"]

    def join_pt(items):
        if not items:
            return ""
        if len(items) == 1:
            return items[0]
        return ", ".join(items[:-1]) + " e " + items[-1]

    bits = []
    if deficit:
        bits.append(f"{join_pt(deficit)} fecha(m) em <b>déficit de produção vs. consumo</b> (a produção não cobre o consumo do ano)")
    if equilibrado:
        bits.append(f"{join_pt(equilibrado)} está(ão) em equilíbrio entre produção e consumo")
    if superavit:
        bits.append(f"{join_pt(superavit)} fecha(m) em <b>superávit de produção vs. consumo</b> (a produção supera o consumo do ano)")
    balance_sentence = "; ".join(bits) + f" no ciclo {cur2}."

    data1 = extract_const(html, "DATA", occurrence=1)
    pct = {}
    for name, obj in data1.items():
        series = [r["net"] for r in obj["series"]]
        latest = series[-1]
        pct[name] = sum(1 for v in series if v <= latest) / len(series) * 100

    ordered = sorted(pct.items(), key=lambda kv: kv[1], reverse=True)
    top_name, top_pct = ordered[0]
    rest = ordered[1:]

    if top_pct >= 85:
        extra = " — perto do teto —, sinal de que o mercado já precifica boa parte desse aperto"
    elif top_pct <= 15:
        extra = " — perto do piso —, sinal de que o mercado já precifica boa parte dessa fraqueza"
    else:
        extra = ""

    rest_desc = " e ".join(f"{CROP_DISPLAY[n]} ({round(p)})" for n, p in rest)
    cftc_sentence = (
        f"Isso é coerente com o posicionamento dos fundos: em <b>{CROP_DISPLAY[top_name]}, "
        f"a posição líquida comprada dos especuladores está no percentil {round(top_pct)}</b> "
        f"da série histórica desde 2016{extra}. Em {rest_desc} a posição está mais moderada."
    )

    return f"Do lado do balanço mundial, {balance_sentence} {cftc_sentence}"


def fx_paragraph(html):
    data2 = extract_const(html, "DATA", occurrence=2)
    usdbrl = data2["usdbrl"]
    ratio = data2["ratio"]

    cur, avg = usdbrl["current"], usdbrl["avg"]
    diffpct = (cur - avg) / avg * 100 if avg else 0
    if abs(diffpct) < 1:
        fx_txt = f"segue perto da média de 5 anos (R$ {fmt(cur, 2)} vs. média de R$ {fmt(avg, 2)})"
    elif diffpct > 0:
        fx_txt = f"está {fmt(abs(diffpct), 0)}% acima da média de 5 anos (R$ {fmt(cur, 2)} vs. média de R$ {fmt(avg, 2)})"
    else:
        fx_txt = f"está {fmt(abs(diffpct), 0)}% abaixo da média de 5 anos (R$ {fmt(cur, 2)} vs. média de R$ {fmt(avg, 2)})"

    rcur, ravg = ratio["current"], ratio["avg"]
    rdiff = rcur - ravg
    if abs(rdiff) < 0.03:
        ratio_txt = f"está em linha com a referência histórica de {fmt(ravg, 2)}x"
    elif rdiff > 0:
        ratio_txt = f"está acima da referência histórica de {fmt(ravg, 2)}x — soja relativamente mais valorizada que o normal frente ao milho"
    else:
        ratio_txt = f"está abaixo da referência histórica de {fmt(ravg, 2)}x — milho relativamente mais valorizado que o normal frente à soja"

    return f"No câmbio, o USD/BRL {fx_txt}, e a relação de troca soja/milho ({fmt(rcur, 2)}x) {ratio_txt}."


def build_paragraphs(html):
    roni_cur, roni_class, roni_trend = roni_paragraph_bits(html)
    p1 = (
        f"O pano de fundo climático segue sendo o dado mais estrutural do momento: o RONI (índice "
        f"operacional da NOAA) marcou <b>{fmt(roni_cur['roni'])}°C</b> em {roni_cur['season']}/{roni_cur['year']}, "
        f"caracterizando um <b>{roni_class}</b>, com o evento {roni_trend} mês a mês. "
        f"{harvest_sentence(html)}"
    )
    p2 = world_balance_paragraph(html)
    p3 = fx_paragraph(html)
    return [p1, p2, p3]


def apply_read_panel(html, paragraphs):
    pattern = re.compile(
        r'(<h2>Leitura da semana</h2>\s*)<p>.*?</p>\s*<p>.*?</p>\s*<p>.*?</p>',
        re.DOTALL,
    )
    new_block = "\n    ".join(f"<p>{p}</p>" for p in paragraphs)

    def _sub(m):
        return m.group(1) + new_block

    new_html, n = pattern.subn(_sub, html, count=1)
    if n != 1:
        raise RuntimeError(
            "Não encontrei o bloco 'Leitura da semana' pra substituir — "
            "a estrutura do HTML pode ter mudado."
        )
    return new_html


def apply_updated_badge(html):
    now = datetime.now()
    novo = f"{MESES_ABREV[now.month]}/{now.year}"
    pattern = re.compile(
        r'(CONSOLIDADO DOS 5 BLOCOS<br>DADOS MAIS RECENTES: <b>)[^<]+(</b>)'
    )
    new_html, n = pattern.subn(lambda m: m.group(1) + novo + m.group(2), html, count=1)
    if n != 1:
        raise RuntimeError("Não encontrei o selo 'DADOS MAIS RECENTES' pra atualizar.")
    return new_html


def update_html(html_path: str) -> str:
    html = load_html(html_path)
    paragraphs = build_paragraphs(html)
    html = apply_read_panel(html, paragraphs)
    html = apply_updated_badge(html)
    return html


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "../members/mig7lpqvfqpa36k5v3u8rc98/index.html"
    new_html = update_html(path)
    save_html(path, new_html)
    print(f"[generate_resumo] 'Leitura da semana' e selo de atualização regenerados em {path}")
