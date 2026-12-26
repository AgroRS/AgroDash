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


def fmt(x, casas=1):
    return f"{x:.{casas}f}".replace(".", ",")


def fmt_mt(x):
    """Formata Mt no padrão pt-BR, com separador de milhar quando >= 1000
    (ex.: 1297.086 -> '1.297'; 441.715 -> '441,7')."""
    casas = 0 if abs(x) >= 1000 else 1
    s = f"{x:,.{casas}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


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
        if abs(diff2) < 3:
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


def _eua_stat_card(crop_disp, cur, prev):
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
        seasons = sorted(ec[crop_disp].keys())
        cur, prev = _eua_latest_pair(ec[crop_disp][seasons[-1]])
        if cur is not None:
            us_picks.append((crop_disp, cur, prev))
    us_cards = [_eua_stat_card(disp, cur, prev) for disp, cur, prev in us_picks]

    strip_html = (
        '<div class="status-strip">\n'
        + "\n".join(bra_cards + us_cards) + "\n"
        + "    </div>"
    )

    br_sentence = harvest_sentence(html)
    if br_sentence.startswith("No Brasil, "):
        br_sentence = "🇧🇷 " + br_sentence[len("No Brasil, "):]
    us_bits = [f"{disp} em {fmt(cur['v'], 0)}% bom+ótimo" for disp, cur, prev in us_picks]
    us_txt = f" 🇺🇸 EUA (USDA NASS): {', '.join(us_bits)}." if us_bits else ""
    note_html = f'<p class="crop-note">{br_sentence}{us_txt}</p>'

    return strip_html, note_html


# ---- cards de prévia: Bloco 3 · Oferta & Demanda ----

CORRELACAO_CARD_HTML = (
    '      <div class="stat-card">\n'
    '        <div class="cap2">Correlação preço x estoque final (negativa)</div>\n'
    '        <div class="delta" style="font-size:13px;color:var(--foam);margin-top:2px;line-height:1.9;">\n'
    '          Soja (EUA) — −70%<br>\n'
    '          Milho (EUA) — −67%<br>\n'
    '          Algodão (Índia) — −68%\n'
    '        </div>\n'
    '      </div>'
)


def _crop_world_card(crop_disp, w, price_txt):
    diff = w["prod"] - w["cons"]
    pct_diff = diff / w["cons"] * 100 if w["cons"] else 0
    stock_pct = w["end"] / w["cons"] * 100 if w["cons"] else 0
    if abs(pct_diff) < 0.5:
        delta_txt = f"Prod. = Cons. ({fmt_mt(w['cons'])} Mt) — equilibrado · {price_txt}"
        cls = ""
    elif diff < 0:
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
    cur2 = crops["soja"]["cur2"]
    h3_new = f"<h3>Oferta &amp; Demanda mundial ({cur2.split('-')[0]})</h3>"

    price_txt = {
        "soja": f"${fmt(data2['cbot_soja']['current'], 2)}/bu",
        "milho": f"${fmt(data2['cbot_milho']['current'], 2)}/bu",
        "algodao": f"{fmt(data2['cotton']['current'], 1)}¢/lb",
    }

    status = {}
    cards = []
    for name in ("soja", "milho", "algodao"):
        w = crops[name]["world"][crops[name]["cur2"]]
        cards.append(_crop_world_card(disp[name], w, price_txt[name]))
        diff = w["prod"] - w["cons"]
        pct_diff = diff / w["cons"] * 100 if w["cons"] else 0
        status[name] = "equilibrado" if abs(pct_diff) < 0.5 else ("déficit" if diff < 0 else "superávit")

    strip_html = (
        '<div class="status-strip">\n'
        + "\n".join(cards) + "\n"
        + CORRELACAO_CARD_HTML + "\n"
        + "    </div>"
    )

    def join_pt(items):
        if not items:
            return ""
        if len(items) == 1:
            return items[0]
        return ", ".join(items[:-1]) + " e " + items[-1]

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
        bits.append(f"{join_pt(equilibrado)} {v1} <b>{adj}</b> (produção = consumo)")
    if superavit:
        v1 = plural_verb(superavit, "fecha", "fecham")
        bits.append(f"{join_pt(superavit)} {v1} em <b>superávit</b> de produção vs. consumo")
    sentence = ". ".join(b[0].upper() + b[1:] for b in bits) + "."
    note_html = (
        f'<p class="crop-note">{sentence} As correlações preço x estoque seguem <b>negativas</b> nas '
        f"três culturas: quanto maior o estoque final mais relevante pra cada uma, menor tende a ser o "
        f"preço — e vice-versa.</p>"
    )

    return h3_new, strip_html, note_html


# ---- cards de prévia: Bloco 4 · Hedge Funds ----

def _position_label(net, pct):
    side = "comprada" if net >= 0 else "vendida"
    if pct >= 85:
        extremo, cls = "perto do teto histórico", "warn"
    elif pct <= 15:
        extremo, cls = "perto do piso histórico", "warn"
    elif pct >= 60:
        extremo, cls = "moderadamente comprados", ""
    elif pct <= 40:
        extremo, cls = "moderadamente vendidos", ""
    else:
        extremo, cls = "próximo da média histórica", ""
    if extremo in ("próximo da média histórica", "perto do teto histórico", "perto do piso histórico"):
        extremo = f"{extremo} ({side})"
    return extremo, cls


def hedge_preview(html):
    d1 = extract_const(html, "DATA", occurrence=1)
    disp = {"soja": "Soja", "milho": "Milho", "algodao": "Algodão"}
    h3_new = f"<h3>Posição de Hedge Funds (CFTC, {_fmt_iso_date(d1['soja']['current_date'])})</h3>"

    cards = []
    percentiles = {}
    sides = {}
    for name in ("soja", "milho", "algodao"):
        obj = d1[name]
        net, pct = obj["current"], obj["percentile"]
        percentiles[name] = pct
        sides[name] = "comprada" if net >= 0 else "vendida"
        extremo, cls = _position_label(net, pct)
        cls_attr = f" {cls}" if cls else ""
        cards.append(
            '      <div class="stat-card">\n'
            f'        <div class="cap2">{disp[name]} · Posição líquida</div>\n'
            f'        <div class="v2">{fmt(abs(net) / 1000, 1)}<small>mil contratos</small></div>\n'
            f'        <div class="delta{cls_attr}">Percentil {round(pct)} · {extremo}</div>\n'
            '      </div>'
        )

    extremo_name = max(percentiles, key=lambda n: abs(percentiles[n] - 50))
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
        lado_txt = f"Todos os três em <b>posição líquida {sides['soja']}</b> (fundos apostando em {'alta' if sides['soja'] == 'comprada' else 'baixa'})"
    else:
        compradas = [disp[n].lower() for n, s in sides.items() if s == "comprada"]
        vendidas = [disp[n].lower() for n, s in sides.items() if s == "vendida"]
        bits = []
        if compradas:
            bits.append(f"{', '.join(compradas)} em posição líquida <b>comprada</b>")
        if vendidas:
            bits.append(f"{', '.join(vendidas)} em posição líquida <b>vendida</b>")
        lado_txt = " e ".join(bits)
    lado_txt = lado_txt[0].upper() + lado_txt[1:]
    note_html = (
        f'<p class="crop-note">{lado_txt}. O <b>{disp[extremo_name].lower()}</b> se destaca como o mais '
        f"esticado historicamente frente à própria série de 10 anos.</p>"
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
    n_anos = max(1, round(len(d2["series"]) / 52))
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
        ratio_delta, cls_r = f"Em linha com a referência histórica ({fmt(ratio['avg'], 2)}x)", ""
    elif rdiff > 0:
        ratio_delta, cls_r = f"Acima da referência histórica (média: {fmt(ratio['avg'], 2)}x)", "up"
    else:
        ratio_delta, cls_r = f"Abaixo da referência histórica (média: {fmt(ratio['avg'], 2)}x)", "down"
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
    html = apply_block_previews(html)
    return html


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "../members/mig7lpqvfqpa36k5v3u8rc98/index.html"
    new_html = update_html(path)
    save_html(path, new_html)
    print(f"[generate_resumo] 'Leitura da semana' e selo de atualização regenerados em {path}")
