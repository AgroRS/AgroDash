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

Além dos 3 parágrafos e do selo, este script também regenera os cards de
prévia de cada bloco (Blocos 1-5) que aparecem nesta mesma página — eles
ficavam como HTML estático, escrito uma vez e nunca mais tocado, enquanto
os blocos completos (páginas b1-b5) seguiam sendo atualizados normalmente
— ver `apply_block_previews`. Exceção: as duas chances percentuais da
NOAA CPC no card de Clima (persistência/recorde do El Niño) não têm fonte
baixável — mesmo problema já identificado e descartado pra Argentina/BCR
— então esse card específico continua sendo revisado manualmente.
"""
import re
import sys
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from inject_utils import load_html, save_html, extract_const

MESES_ABREV = {
    1: "JAN", 2: "FEV", 3: "MAR", 4: "ABR", 5: "MAI", 6: "JUN",
    7: "JUL", 8: "AGO", 9: "SET", 10: "OUT", 11: "NOV", 12: "DEZ",
}

MESES_ABREV_MIN = {
    1: "jan", 2: "fev", 3: "mar", 4: "abr", 5: "mai", 6: "jun",
    7: "jul", 8: "ago", 9: "set", 10: "out", 11: "nov", 12: "dez",
}

CROP_DISPLAY = {"soja": "soja", "milho": "milho", "algodao": "algodão"}


# até esta distância (p.p.) o ritmo de campo conta como "dentro da média"
LIMIAR_MEDIA_PTS = 3


def fmt(x, casas=1):
    """Decimal com vírgula; arredonda 0,045 pra 0,05, como as páginas de detalhe."""
    q = Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-casas), rounding=ROUND_HALF_UP)
    return str(q).replace(".", ",")


def fmt_mt(x):
    """Formata Mt no padrão pt-BR, com separador de milhar quando >= 1000
    (ex.: 1297.086 -> '1.297'; 441.715 -> '441,7')."""
    casas = 0 if abs(x) >= 1000 else 1
    s = f"{x:,.{casas}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def join_pt(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " e " + items[-1]


def anos_de_serie(data2):
    return max(1, round(len(data2["series"]) / 52))


def balanco_status(w):
    """Compara produção e consumo do ano; até 0,5% de diferença é equilíbrio."""
    pct = (w["prod"] - w["cons"]) / w["cons"] * 100
    return "equilibrado" if abs(pct) < 0.5 else ("déficit" if pct < 0 else "superávit")


def _fmt_ddmm_label(label):
    """'25/09' -> '25/set'."""
    d, m = label.split("/")
    return f"{d}/{MESES_ABREV_MIN[int(m)]}"


def _fmt_iso_date(iso):
    """'2026-12-21' -> '21/dez/26'."""
    y, m, d = iso.split("-")
    return f"{d}/{MESES_ABREV_MIN[int(m)]}/{y[2:]}"


# ---- substituição de um <div ...>...</div> contando chaves/tags, não por
# regex gulosa — necessário porque o status-strip de cada bloco tem divs
# aninhadas (stat-card dentro de status-strip) ----
_DIV_TAG_RE = re.compile(r"<div\b|</div>")


def _div_end(html, start):
    """`start` aponta pro '<' de uma tag <div ...> de abertura. Retorna o
    índice logo após a '</div>' que fecha essa mesma div."""
    depth = 0
    i = start
    while True:
        m = _DIV_TAG_RE.search(html, i)
        if m is None:
            raise RuntimeError("tag <div> não fechada — a estrutura do HTML mudou")
        depth += -1 if m.group(0) == "</div>" else 1
        i = m.end()
        if depth == 0:
            return i


def _update_preview_block(html, anchor_comment, strip_html, note_html, h3_pattern=None, h3_new=None):
    """Substitui, dentro do card de prévia de um bloco (localizado pelo
    comentário-âncora único de cada bloco): o `<h3>` (se h3_pattern/h3_new
    forem passados), o `.status-strip` inteiro e o `<p class="crop-note">`
    seguinte."""
    anchor_idx = html.index(anchor_comment)
    if h3_pattern is not None:
        m = h3_pattern.search(html, anchor_idx)
        if not m:
            raise RuntimeError(f"título não encontrado perto de {anchor_comment!r}")
        html = html[:m.start()] + h3_new + html[m.end():]
    strip_start = html.index('<div class="status-strip"', anchor_idx)
    strip_end = _div_end(html, strip_start)
    html = html[:strip_start] + strip_html + html[strip_end:]
    note_start = html.index('<p class="crop-note">', strip_start)
    note_end = html.index("</p>", note_start) + len("</p>")
    html = html[:note_start] + note_html + html[note_end:]
    return html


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
        trend = "acima" if cur["roni"] > prev["roni"] else "abaixo"
    else:
        trend = "estável"
    if prev is not None:
        trend = (f"{trend} do" if trend != "estável" else "estável frente ao") + f" trimestre anterior ({fmt(prev['roni'], 2)}°C)"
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
        other_seasons = []
        for s2, v2 in obj["series"].items():
            if s2 == cur_season:
                continue
            if idx < len(v2) and v2[idx] is not None:
                others.append(v2[idx])
                other_seasons.append(s2)
        avg = sum(others[-5:]) / len(others[-5:]) if others else None
        avg_seasons = other_seasons[-5:]
        candidates.append({
            "key": key, "season": cur_season, "week": labels[idx],
            "value": v, "avg": avg,
            "prior_season": avg_seasons[-1] if avg_seasons else None,
            "prior_val": others[-1] if others else None,
            "avg_span": (f"{avg_seasons[0]}–{avg_seasons[-1]}" if len(avg_seasons) > 1
                         else (avg_seasons[0] if avg_seasons else None)),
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
            if abs(diff) < LIMIAR_MEDIA_PTS:
                clause += f", em linha com a média {p['avg_span']} para a mesma semana"
            else:
                clause += (f", {fmt(abs(diff))} p.p. {'à frente' if diff > 0 else 'atrás'} da média "
                           f"{p['avg_span']} para a mesma semana")
        clauses.append(clause)
    return f"No Brasil, {'; '.join(clauses)}."


def mais_esticado(data1):
    """Cultura com a posição mais distante do meio da própria série histórica."""
    return max(data1, key=lambda n: abs(data1[n]["percentile"] - 50))


def lado(obj):
    return "comprada" if obj["current"] >= 0 else "vendida"


def world_balance_paragraph(html):
    crops = extract_const(html, "CROPS")
    grupos = {}
    for name, c in crops.items():
        grupos.setdefault(balanco_status(c["world"][c["cur2"]]), []).append(CROP_DISPLAY[name])

    bits = []
    if "déficit" in grupos:
        g = grupos["déficit"]
        bits.append(f"{join_pt(g)} {'têm' if len(g) > 1 else 'tem'} <b>consumo acima da produção</b>")
    if "equilibrado" in grupos:
        g = grupos["equilibrado"]
        bits.append(f"{join_pt(g)} {'estão' if len(g) > 1 else 'está'} em equilíbrio entre produção e consumo")
    if "superávit" in grupos:
        g = grupos["superávit"]
        bits.append(f"{join_pt(g)} {'têm' if len(g) > 1 else 'tem'} <b>produção acima do consumo</b>")
    ref = crops["soja"]
    balance = (f"No balanço mundial da safra {ref['season']} (relatório de "
               f"{ref['colDisplay'][ref['cur2']].lower()}), {'; '.join(bits)}.")

    data1 = extract_const(html, "DATA", occurrence=1)
    top = mais_esticado(data1)
    desde = data1[top]["series"][0]["date"][:4]
    resto = join_pt([f"{CROP_DISPLAY[n]} ({lado(o)}, percentil {round(o['percentile'])})"
                     for n, o in data1.items() if n != top])
    funds = (f"Entre os fundos, a posição mais distante do normal é a de <b>{CROP_DISPLAY[top]}: "
             f"líquida {lado(data1[top])}, no percentil {round(data1[top]['percentile'])}</b> da série "
             f"desde {desde}. As demais: {resto}.")
    return f"{balance} {funds}"


def fx_paragraph(html):
    data2 = extract_const(html, "DATA", occurrence=2)
    usdbrl = data2["usdbrl"]
    ratio = data2["ratio"]

    cur, avg = usdbrl["current"], usdbrl["avg"]
    n_anos = anos_de_serie(data2)
    diffpct = (cur - avg) / avg * 100 if avg else 0
    if abs(diffpct) < 1:
        fx_txt = f"segue perto da média de {n_anos} anos (R$ {fmt(cur, 2)} vs. média de R$ {fmt(avg, 2)})"
    elif diffpct > 0:
        fx_txt = f"está {fmt(abs(diffpct), 0)}% acima da média de {n_anos} anos (R$ {fmt(cur, 2)} vs. média de R$ {fmt(avg, 2)})"
    else:
        fx_txt = f"está {fmt(abs(diffpct), 0)}% abaixo da média de {n_anos} anos (R$ {fmt(cur, 2)} vs. média de R$ {fmt(avg, 2)})"

    rcur, ravg = ratio["current"], ratio["avg"]
    rdiff = rcur - ravg
    if abs(rdiff) < 0.03:
        ratio_txt = f"está em linha com a média do mesmo período ({fmt(ravg, 2)}x)"
    elif rdiff > 0:
        ratio_txt = f"está acima da média do mesmo período ({fmt(ravg, 2)}x) — soja relativamente mais valorizada que o normal frente ao milho"
    else:
        ratio_txt = f"está abaixo da média do mesmo período ({fmt(ravg, 2)}x) — milho relativamente mais valorizado que o normal frente à soja"

    return f"No câmbio, o USD/BRL {fx_txt}, e a relação de troca soja/milho ({fmt(rcur, 2)}x) {ratio_txt}."


# ---- cards de prévia: Bloco 2 · Condições de lavoura ----

def _bra_stat_card(c):
    crop, stage = c["key"].split("|")
    titulo = f"🇧🇷 {crop} · {stage} ({_fmt_ddmm_label(c['week'])})"
    parts = []
    cls = ""
    if c["prior_val"] is not None:
        diff = c["value"] - c["prior_val"]
        direction = "acima" if diff >= 0 else "abaixo"
        parts.append(f"{fmt(abs(diff))} pts {direction} da safra {c['prior_season']} ({fmt(c['prior_val'])}%)")
        cls = "down" if diff < -0.05 else ("up" if diff > 0.05 else "")
    if c["avg"] is not None:
        diff2 = c["value"] - c["avg"]
        if abs(diff2) < LIMIAR_MEDIA_PTS:
            parts.append(f"dentro da média {c['avg_span']} ({fmt(c['avg'])}%)")
        else:
            direction2 = "acima" if diff2 >= 0 else "abaixo"
            parts.append(f"{direction2} da média {c['avg_span']} ({fmt(c['avg'])}%)")
    delta_txt = "; ".join(parts) if parts else "Sem comparação histórica disponível"
    cls_attr = f" {cls}" if cls else ""
    return (
        '      <div class="stat-card">\n'
        f'        <div class="cap2">{titulo}</div>\n'
        f'        <div class="v2">{fmt(c["value"])}<small>%</small></div>\n'
        f'        <div class="delta{cls_attr}">{delta_txt}</div>\n'
        '      </div>'
    )


def _eua_latest_pair(series):
    pts = [e for e in series if e.get("v") is not None]
    if not pts:
        return None, None
    cur = pts[-1]
    prev = pts[-2] if len(pts) > 1 else None
    return cur, prev


def _eua_encerrada(season, cur):
    d, m = map(int, cur["week"].split("/"))
    return (datetime.now() - datetime(int(season[:4]), m, d)).days > 21


def _eua_stat_card(crop_disp, cur, prev, season):
    delta_txt = "Sem comparação disponível"
    cls = ""
    if prev is not None:
        diff = cur["v"] - prev["v"]
        if abs(diff) < 0.5:
            delta_txt = "Estável vs. semana anterior"
        elif diff > 0:
            delta_txt = f"▲ {fmt(abs(diff), 0)} pts vs. semana anterior"
            cls = "up"
        else:
            delta_txt = f"▼ {fmt(abs(diff), 0)} pts vs. semana anterior"
            cls = "down"
    if _eua_encerrada(season, cur):
        delta_txt = f"Leitura final da safra {season}"
        cls = ""
    cls_attr = f" {cls}" if cls else ""
    titulo = f"🇺🇸 {crop_disp} · Bom+Ótimo ({_fmt_ddmm_label(cur['week'])})"
    return (
        '      <div class="stat-card">\n'
        f'        <div class="cap2">{titulo}</div>\n'
        f'        <div class="v2">{fmt(cur["v"], 0)}<small>%</small></div>\n'
        f'        <div class="delta{cls_attr}">{delta_txt}</div>\n'
        '      </div>'
    )


def lavoura_preview(html):
    bra_picks = harvest_highlight(html, max_items=2)
    bra_cards = [_bra_stat_card(c) for c in bra_picks]

    ec = extract_const(html, "EUA_CONDITION")
    us_picks = []
    for crop_disp in ("Soja", "Milho"):
        season = max(s for s, pts in ec[crop_disp].items() if _eua_latest_pair(pts)[0])
        cur, prev = _eua_latest_pair(ec[crop_disp][season])
        us_picks.append((crop_disp, cur, prev, season))
    us_cards = [_eua_stat_card(*pick) for pick in us_picks]

    strip_html = (
        '<div class="status-strip">\n'
        + "\n".join(bra_cards + us_cards) + "\n"
        + "    </div>"
    )

    br_sentence = harvest_sentence(html)
    if br_sentence.startswith("No Brasil, "):
        br_sentence = "🇧🇷 " + br_sentence[len("No Brasil, "):]
    us_bits = [f"{disp} em {fmt(cur['v'], 0)}% bom+ótimo" for disp, cur, prev, season in us_picks]
    us_final = all(_eua_encerrada(season, cur) for _, cur, _, season in us_picks)
    us_txt = f" 🇺🇸 EUA (USDA NASS): {', '.join(us_bits)}{' (leitura final da safra)' if us_final else ''}."
    note_html = f'<p class="crop-note">{br_sentence}{us_txt}</p>'

    return strip_html, note_html


# ---- cards de prévia: Bloco 3 · Oferta & Demanda ----

def _pearson(xs, ys):
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return num / (sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys)) ** 0.5


def correlacao_estoque_preco(name, crop):
    """(país, r) — mesma regra do gráfico do Bloco 3: soja fixa nos EUA, as
    demais no país com maior |r|."""
    cols = [c for c in [*crop["years"], crop["cur"], crop["cur2"]] if c and crop["price"].get(c) is not None]
    paises = ["EUA"] if name == "soja" else [p for p in crop["rowLabels"] if p != "Outros"]
    preco = [crop["price"][c] for c in cols]
    rs = {p: _pearson([crop["endCountry"][c][p] for c in cols], preco) for p in paises}
    pais = max(rs, key=lambda p: abs(rs[p]))
    return pais, rs[pais]


def _correlacao_card(correl):
    linhas = "<br>\n".join(f"          {d} ({pais}): {fmt(r, 2).replace('-', '−')}" for d, (pais, r) in correl.items())
    return (
        '      <div class="stat-card">\n'
        '        <div class="cap2">Correlação preço x estoque final (r)</div>\n'
        '        <div class="delta" style="font-size:13px;color:var(--foam);margin-top:2px;line-height:1.9;">\n'
        f'{linhas}\n'
        '        </div>\n'
        '      </div>'
    )


def _crop_world_card(crop_disp, w, price_txt):
    status = balanco_status(w)
    stock_pct = w["end"] / w["cons"] * 100
    if status == "equilibrado":
        delta_txt = f"Equilibrado: prod. {fmt_mt(w['prod'])} Mt ≈ cons. {fmt_mt(w['cons'])} Mt · {price_txt}"
        cls = ""
    elif status == "déficit":
        delta_txt = f"Déficit: prod. {fmt_mt(w['prod'])} Mt &lt; cons. {fmt_mt(w['cons'])} Mt · {price_txt}"
        cls = "down"
    else:
        delta_txt = f"Superávit: prod. {fmt_mt(w['prod'])} Mt &gt; cons. {fmt_mt(w['cons'])} Mt · {price_txt}"
        cls = "up"
    cls_attr = f" {cls}" if cls else ""
    return (
        '      <div class="stat-card">\n'
        f'        <div class="cap2">{crop_disp} · Estoque final / Consumo</div>\n'
        f'        <div class="v2">{fmt(stock_pct)}<small>%</small></div>\n'
        f'        <div class="delta{cls_attr}">{delta_txt}</div>\n'
        '      </div>'
    )


def oferta_preview(html):
    crops = extract_const(html, "CROPS")
    data2 = extract_const(html, "DATA", occurrence=2)
    disp = {"soja": "Soja", "milho": "Milho", "algodao": "Algodão"}
    soja = crops["soja"]
    h3_new = f"<h3>Oferta &amp; Demanda mundial ({soja['colDisplay'][soja['cur2']]})</h3>"

    price_txt = {
        "soja": f"${fmt(data2['cbot_soja']['current'], 2)}/bu",
        "milho": f"${fmt(data2['cbot_milho']['current'], 2)}/bu",
        "algodao": f"{fmt(data2['cotton']['current'], 1)}¢/lb",
    }

    correl = {disp[n]: correlacao_estoque_preco(n, crops[n]) for n in disp}
    status = {}
    cards = []
    for name in ("soja", "milho", "algodao"):
        w = crops[name]["world"][crops[name]["cur2"]]
        cards.append(_crop_world_card(disp[name], w, price_txt[name]))
        status[name] = balanco_status(w)

    strip_html = (
        '<div class="status-strip">\n'
        + "\n".join(cards) + "\n"
        + _correlacao_card(correl) + "\n"
        + "    </div>"
    )

    def plural_verb(items, sing, plur):
        return plur if len(items) > 1 else sing

    GENDER = {"soja": "f", "milho": "m", "algodão": "m"}

    deficit = [disp[n].lower() for n, s in status.items() if s == "déficit"]
    equilibrado = [disp[n].lower() for n, s in status.items() if s == "equilibrado"]
    superavit = [disp[n].lower() for n, s in status.items() if s == "superávit"]

    bits = []
    if deficit:
        v1 = plural_verb(deficit, "fecha", "fecham")
        v2 = plural_verb(deficit, "produz", "produzem")
        bits.append(f"{join_pt(deficit)} {v1} a safra <b>consumindo mais do que {v2}</b> — a diferença vem do estoque acumulado em anos anteriores")
    if equilibrado:
        v1 = plural_verb(equilibrado, "está", "estão")
        fem = all(GENDER.get(e, "m") == "f" for e in equilibrado)
        plural = len(equilibrado) > 1
        adj = ("equilibradas" if plural else "equilibrada") if fem else ("equilibrados" if plural else "equilibrado")
        bits.append(f"{join_pt(equilibrado)} {v1} <b>{adj}</b> (produção próxima do consumo)")
    if superavit:
        v1 = plural_verb(superavit, "fecha", "fecham")
        bits.append(f"{join_pt(superavit)} {v1} em <b>superávit</b> de produção vs. consumo")
    sentence = ". ".join(b[0].upper() + b[1:] for b in bits) + "."
    if all(r < 0 for _, r in correl.values()):
        correl_txt = (" As correlações preço x estoque seguem <b>negativas</b> nas três culturas: quanto maior o "
                      "estoque final, menor tende a ser o preço — e vice-versa.")
    else:
        correl_txt = ""
    note_html = (
        f'<p class="crop-note">{sentence}{correl_txt}</p>'
    )

    return h3_new, strip_html, note_html


# ---- cards de prévia: Bloco 4 · Hedge Funds ----

def _position_label(net, pct):
    side = "comprados" if net >= 0 else "vendidos"
    if pct >= 85:
        return f"{side}, perto do teto histórico", "warn"
    if pct <= 15:
        return f"{side}, perto do piso histórico", "warn"
    if pct >= 60:
        return f"{side}, acima do nível típico", ""
    if pct <= 40:
        return f"{side}, abaixo do nível típico", ""
    return f"{side}, perto do nível típico", ""


def hedge_preview(html):
    d1 = extract_const(html, "DATA", occurrence=1)
    disp = {"soja": "Soja", "milho": "Milho", "algodao": "Algodão"}
    h3_new = f"<h3>Posição de Hedge Funds (CFTC, {_fmt_iso_date(d1['soja']['current_date'])})</h3>"

    cards = []
    sides = {}
    for name in ("soja", "milho", "algodao"):
        obj = d1[name]
        net, pct = obj["current"], obj["percentile"]
        sides[name] = lado(obj)
        extremo, cls = _position_label(net, pct)
        cls_attr = f" {cls}" if cls else ""
        cards.append(
            '      <div class="stat-card">\n'
            f'        <div class="cap2">{disp[name]} · Posição líquida</div>\n'
            f'        <div class="v2">{fmt(net / 1000, 1).replace("-", "−")}<small>mil contratos</small></div>\n'
            f'        <div class="delta{cls_attr}">Percentil {round(pct)} · {extremo}</div>\n'
            '      </div>'
        )

    extremo_name = mais_esticado(d1)
    cards.append(
        '      <div class="stat-card">\n'
        '        <div class="cap2">Leitura conjunta</div>\n'
        f'        <div class="v2" style="font-size:16px;">{disp[extremo_name]} é o extremo</div>\n'
        f'        <div class="delta">Fundos mais "esticados" {"na" if extremo_name == "soja" else "no"} '
        f'{disp[extremo_name].lower()} que nas outras duas culturas</div>\n'
        '      </div>'
    )

    strip_html = '<div class="status-strip">\n' + "\n".join(cards) + "\n    </div>"

    all_same = len(set(sides.values())) == 1
    if all_same:
        lado_txt = f"As três culturas em <b>posição líquida {sides['soja']}</b> (fundos apostando em {'alta' if sides['soja'] == 'comprada' else 'baixa'})"
    else:
        compradas = [disp[n].lower() for n, s in sides.items() if s == "comprada"]
        vendidas = [disp[n].lower() for n, s in sides.items() if s == "vendida"]
        bits = []
        if compradas:
            bits.append(f"{join_pt(compradas)} em posição líquida <b>comprada</b>")
        if vendidas:
            bits.append(f"{join_pt(vendidas)} em posição líquida <b>vendida</b>")
        lado_txt = " e ".join(bits)
    lado_txt = lado_txt[0].upper() + lado_txt[1:]
    note_html = (
        f'<p class="crop-note">{lado_txt}. {"A" if extremo_name == "soja" else "O"} <b>{disp[extremo_name].lower()}</b> tem a posição '
        f"mais distante do normal, frente à própria série de {len(d1[extremo_name]['series']) // 52} anos.</p>"
    )

    return h3_new, strip_html, note_html


# ---- cards de prévia: Bloco 5 · Contratos & Câmbio ----

def _price_card(label, unit, obj, prefix="", casas=2, limiar=0.005):
    cur, change = obj["current"], obj["change"]
    if abs(change) < limiar:
        delta_txt = "Estável vs. semana anterior"
        cls = ""
    elif change > 0:
        delta_txt = f"▲ {prefix}{fmt(abs(change), casas)} vs. semana anterior"
        cls = "up"
    else:
        delta_txt = f"▼ {prefix}{fmt(abs(change), casas)} vs. semana anterior"
        cls = "down"
    cls_attr = f" {cls}" if cls else ""
    return (
        '      <div class="stat-card">\n'
        f'        <div class="cap2">{label}</div>\n'
        f'        <div class="v2">{prefix}{fmt(cur, casas)}<small>{unit}</small></div>\n'
        f'        <div class="delta{cls_attr}">{delta_txt}</div>\n'
        '      </div>'
    )


def cambio_preview(html):
    d2 = extract_const(html, "DATA", occurrence=2)
    h3_new = f"<h3>Contratos &amp; Câmbio ({_fmt_iso_date(d2['cbot_soja']['current_date'])})</h3>"

    soja_card = _price_card("CBOT Soja", "/bu", d2["cbot_soja"], prefix="$")
    milho_card = _price_card("CBOT Milho", "/bu", d2["cbot_milho"], prefix="$")
    cotton_card = _price_card("ICE Algodão", "¢/lb", d2["cotton"], limiar=0.05)

    usdbrl = d2["usdbrl"]
    diffpct = (usdbrl["current"] - usdbrl["avg"]) / usdbrl["avg"] * 100 if usdbrl["avg"] else 0
    n_anos = anos_de_serie(d2)
    if abs(diffpct) < 1:
        usdbrl_delta, cls_fx = f"Perto da média de {n_anos} anos (R$ {fmt(usdbrl['avg'], 2)})", ""
    elif diffpct > 0:
        usdbrl_delta, cls_fx = f"{fmt(abs(diffpct), 0)}% acima da média de {n_anos} anos (R$ {fmt(usdbrl['avg'], 2)})", "up"
    else:
        usdbrl_delta, cls_fx = f"{fmt(abs(diffpct), 0)}% abaixo da média de {n_anos} anos (R$ {fmt(usdbrl['avg'], 2)})", "down"
    cls_fx_attr = f" {cls_fx}" if cls_fx else ""
    usdbrl_card = (
        '      <div class="stat-card">\n'
        '        <div class="cap2">USD/BRL</div>\n'
        f'        <div class="v2">{fmt(usdbrl["current"], 2)}<small> R$</small></div>\n'
        f'        <div class="delta{cls_fx_attr}">{usdbrl_delta}</div>\n'
        '      </div>'
    )

    ratio = d2["ratio"]
    rdiff = ratio["current"] - ratio["avg"]
    if abs(rdiff) < 0.03:
        ratio_delta, cls_r = f"Em linha com a média de {n_anos} anos ({fmt(ratio['avg'], 2)}x)", ""
    elif rdiff > 0:
        ratio_delta, cls_r = f"Acima da média de {n_anos} anos ({fmt(ratio['avg'], 2)}x)", "up"
    else:
        ratio_delta, cls_r = f"Abaixo da média de {n_anos} anos ({fmt(ratio['avg'], 2)}x)", "down"
    cls_r_attr = f" {cls_r}" if cls_r else ""
    ratio_card = (
        '      <div class="stat-card">\n'
        '        <div class="cap2">Relação Soja/Milho</div>\n'
        f'        <div class="v2">{fmt(ratio["current"], 2)}<small>x</small></div>\n'
        f'        <div class="delta{cls_r_attr}">{ratio_delta}</div>\n'
        '      </div>'
    )

    strip_html = (
        '<div class="status-strip" style="grid-template-columns:repeat(5,1fr);">\n'
        + "\n".join([soja_card, milho_card, usdbrl_card, ratio_card, cotton_card]) + "\n"
        + "    </div>"
    )

    grain_up = d2["cbot_soja"]["change"] > 0 and d2["cbot_milho"]["change"] > 0
    grain_down = d2["cbot_soja"]["change"] < 0 and d2["cbot_milho"]["change"] < 0
    if grain_down:
        grain_txt = "Semana de <b>queda nos dois preços</b> em grãos (soja e milho)"
    elif grain_up:
        grain_txt = "Semana de <b>alta nos dois preços</b> em grãos (soja e milho)"
    else:
        grain_txt = "Semana mista em grãos (soja e milho em direções opostas)"
    cotton_change = d2["cotton"]["change"]
    cotton_dir = "subiu" if cotton_change > 0 else ("caiu" if cotton_change < 0 else "ficou estável")
    note_html = (
        f'<p class="crop-note">{grain_txt}, enquanto o <b>algodão {cotton_dir}</b> — câmbio em '
        f'R$ {fmt(usdbrl["current"], 2)} por dólar.</p>'
    )

    return h3_new, strip_html, note_html


def apply_block_previews(html):
    lavoura_strip, lavoura_note = lavoura_preview(html)
    html = _update_preview_block(
        html,
        "<!-- ===================== BLOCO 2 · CONDIÇÕES DE LAVOURA ===================== -->",
        lavoura_strip, lavoura_note,
    )

    oferta_h3, oferta_strip, oferta_note = oferta_preview(html)
    html = _update_preview_block(
        html,
        "<!-- ===================== BLOCO 3 · OFERTA & DEMANDA ===================== -->",
        oferta_strip, oferta_note,
        h3_pattern=re.compile(r"<h3>Oferta &amp; Demanda mundial \([^)]*\)</h3>"),
        h3_new=oferta_h3,
    )

    hedge_h3, hedge_strip, hedge_note = hedge_preview(html)
    html = _update_preview_block(
        html,
        "<!-- ===================== BLOCO 4 · HEDGE FUNDS ===================== -->",
        hedge_strip, hedge_note,
        h3_pattern=re.compile(r"<h3>Posição de Hedge Funds \(CFTC, [^)]*\)</h3>"),
        h3_new=hedge_h3,
    )

    cambio_h3, cambio_strip, cambio_note = cambio_preview(html)
    html = _update_preview_block(
        html,
        "<!-- ===================== BLOCO 5 · CONTRATOS & CÂMBIO ===================== -->",
        cambio_strip, cambio_note,
        h3_pattern=re.compile(r"<h3>Contratos &amp; Câmbio \([^)]*\)</h3>"),
        h3_new=cambio_h3,
    )

    return html


def build_paragraphs(html):
    roni_cur, roni_class, roni_trend = roni_paragraph_bits(html)
    p1 = (
        f"O pano de fundo climático segue sendo o dado mais estrutural do momento: o RONI (índice "
        f"operacional da NOAA) marcou <b>{fmt(roni_cur['roni'], 2)}°C</b> em {roni_cur['season']}/{roni_cur['year']}, "
        f"<b>{roni_class}</b>, {roni_trend}. "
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
    html = apply_block_previews(html)
    return html


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "../members/mig7lpqvfqpa36k5v3u8rc98/index.html"
    new_html = update_html(path)
    save_html(path, new_html)
    print(f"[generate_resumo] 'Leitura da semana' e selo de atualização regenerados em {path}")
