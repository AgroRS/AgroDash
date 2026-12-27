"""
Textos de El Niño/La Niña: o painel "hoje" e o cabeçalho da página Clima e o
card de Clima do Resumo.

São modelos fixos preenchidos com números que fetch_clima.py já gravou:
RONI_SERIES (temperatura medida e projeção) e ENSO_PROB (chance oficial de
cada força por trimestre, mais as datas dos boletins da NOAA). Nada é lido do
texto livre do boletim, que muda de redação todo mês.
"""
import re

from inject_utils import extract_const

MES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
SIGLAS = ["DJF", "JFM", "FMA", "MAM", "AMJ", "MJJ", "JJA", "JAS", "ASO", "SON", "OND", "NDJ"]
COR = {"nino": "var(--coral)", "nina": "var(--teal)", "neutro": "var(--foam-dim)"}
NOME = {"nino": "El Niño", "nina": "La Niña"}
LIMIAR = 0.5
FORTE = 1.5


def num(v, casas=2):
    return f"{v:.{casas}f}".replace(".", ",").replace("-", "−")


def com_sinal(v):
    return ("+" if v > 0 else "") + num(v)


def trimestre(r):
    """{"season": "DJF", "year": 2027} -> "dez/26–fev/27"; "JFM" -> "jan–mar/27"."""
    m, ano = SIGLAS.index(r["season"]), r["year"] % 100
    ini, fim = MES[m - 1], MES[(m + 1) % 12]
    if m == 0:
        return f"{ini}/{ano - 1:02d}–{fim}/{ano:02d}"
    if m == 11:
        return f"{ini}/{ano:02d}–{fim}/{ano + 1:02d}"
    return f"{ini}–{fim}/{ano:02d}"


def data_curta(iso):
    a, m, d = iso.split("-")
    return f"{d}/{MES[int(m) - 1]}/{a[2:]}"


def fase(v):
    return "nino" if v >= LIMIAR else "nina" if v <= -LIMIAR else "neutro"


def forca(v):
    a, fem = abs(v), v < 0
    return ("muito forte" if a >= 2 else "forte" if a >= FORTE
            else ("moderada" if fem else "moderado") if a >= 1 else ("fraca" if fem else "fraco"))


def _ordem(r):
    return r["year"] * 12 + SIGLAS.index(r["season"])


def _posicao(reais, sinal):
    """Colocação do pico do evento atual entre todos do mesmo tipo desde 1950."""
    picos, atual, antes = [], [], None
    for r in reais:
        if sinal * r["roni"] >= LIMIAR and (antes is None or _ordem(r) == antes + 1 or not atual):
            atual.append(sinal * r["roni"])
        else:
            if len(atual) >= 5:   # regra da NOAA para contar como episódio
                picos.append(max(atual))
            atual = []
        antes = _ordem(r)
    return 1 + sum(p > max(atual) for p in picos) if atual else None


def situacao(html):
    """Tudo o que os textos precisam, calculado uma vez."""
    serie = sorted(extract_const(html, "RONI_SERIES"), key=_ordem)
    prob = extract_const(html, "ENSO_PROB")
    reais = [r for r in serie if not r["forecast"]]
    hoje, antes = reais[-1], reais[-2]
    v, f = hoje["roni"], fase(hoje["roni"])
    s = {"hoje": hoje, "antes": antes, "v": v, "fase": f, "prob": prob}

    # chance de cada fase nos trimestres que ainda não foram medidos
    futuros = [{**l, "nina": sum(l["p"][:4]), "neutro": l["p"][4], "nino": sum(l["p"][5:])}
               for l in prob["linhas"] if _ordem(l) > _ordem(hoje)]
    s["futuros"] = futuros

    # viradas: quando a fase mais provável deixa de ser a anterior
    s["viradas"], atual = [], f
    for l in futuros:
        mais = max(("nino", "neutro", "nina"), key=lambda k: (l[k], k == atual))
        if mais != atual:
            s["viradas"].append((mais, l))
            atual = mais

    s["continua"] = None
    if f != "neutro":
        sinal = 1 if v > 0 else -1
        s["eh_forte"] = abs(v) >= FORTE
        faixas = (slice(7, 9) if f == "nino" else slice(0, 2)) if s["eh_forte"] else (slice(5, 9) if f == "nino" else slice(0, 4))
        for l in futuros:   # último trimestre, em sequência, com pelo menos 50% de chance
            c = sum(l["p"][faixas])
            if c < 50:
                break
            s["continua"] = (c, l)

        proj = [sinal * r["roni"] for r in serie if r["forecast"]]
        cresce = max(proj, default=0) - sinal * v
        subiu = sinal * (v - antes["roni"]) >= 0
        s["ritmo"] = ("ganhando força" if cresce > 0.2 else "perto do pico" if cresce > 0 or subiu else "perdendo força")
        s["posicao"] = _posicao(reais, sinal)
    return s


def fonte(prob):
    """Data do boletim; só o mês, se a data não for a da mesma tabela."""
    emissao = prob.get("emissao") or ""
    return data_curta(emissao) if emissao.startswith(prob["boletim"]) else data_curta(prob["boletim"] + "-01")[3:]


def _virada_txt(viradas):
    nomes = {"nino": "o El Niño", "neutro": "a neutralidade", "nina": "a La Niña"}
    return " e ".join(f'{nomes[k]} em {trimestre(l)} (<b style="color:var(--foam)">{l[k]}%</b>)' for k, l in viradas[:2])


def painel(s):
    """Miolo do painel "El Niño e La Niña hoje" da página Clima."""
    f, v, hoje = s["fase"], s["v"], s["hoje"]
    b = lambda t: f'<b style="color:var(--foam)">{t}</b>'
    noaa = f"Segundo a NOAA ({fonte(s['prob'])}), "
    viradas = _virada_txt(s["viradas"])
    if f == "neutro":
        selo = "PACÍFICO NEUTRO"
        txt = f"Não há El Niño nem La Niña agora. {noaa}"
        txt += (f"o mais provável passa a ser {viradas}." if viradas
                else f"a neutralidade segue como a mais provável até {trimestre(s['futuros'][-1])}." if s["futuros"] else "")
    else:
        nome, art, ele = NOME[f], "O" if f == "nino" else "A", "ele" if f == "nino" else "ela"
        selo = nome.upper() + " EM CURSO"
        txt = f"{art} {nome} está {b(forca(v))} e {s['ritmo']}. "
        if s["continua"]:
            c, l = s["continua"]
            txt += f"{noaa}há {b(f'{c}% de chance')} de {ele} {'continuar forte' if s['eh_forte'] else 'continuar'} em {b(trimestre(l))}. "
        elif s["futuros"]:
            txt += f"{noaa}{ele} deve enfraquecer já no próximo trimestre. "
        if viradas:
            txt += f"Depois, o mais provável é {viradas}. "
        if s["posicao"] and s["posicao"] <= 6 and s["eh_forte"]:
            p = s["posicao"]
            ordinal = "" if p == 1 else f"{p}{'º' if f == 'nino' else 'ª'} "
            txt += f"Já é {'o' if f == 'nino' else 'a'} {ordinal}mais forte desde 1950."
    cor = COR[f]
    lado = "acima" if v >= 0 else "abaixo"
    ponteiro = round(min(max((v + 2.5) / 5, 0.01), 0.99) * 100)
    estilo = "" if f == "nino" else f' style="color:{cor};border-color:{cor};background:none"'
    bola = "" if f == "nino" else f' style="background:{cor};box-shadow:none"'
    return f'''<div class="alert-badge"{estilo}><span class="dot"{bola}></span>{selo}</div>
      <div class="cap">Temperatura do mar no Pacífico · {trimestre(hoje)} ({hoje["season"]})</div>
      <div class="big-num" style="color:{cor}">{com_sinal(v)}<small>°C {lado} do normal</small></div>
      <p class="desc">{txt.strip()}</p>
      <div class="gauge-wrap">
        <div class="gauge-track"><div class="gauge-marker" style="left:{ponteiro}%"></div></div>'''


def cabecalho(s):
    prox = s["prob"].get("proxima")
    return (f'Boletim da NOAA: <b>{fonte(s["prob"])}</b>' + (f"<br>Próximo em {data_curta(prox)}" if prox else ""))


def preview(s):
    """(status-strip, nota) do card de Clima no Resumo."""
    f, v, hoje, antes = s["fase"], s["v"], s["hoje"], s["antes"]
    sigla = lambda r: f'{r["season"]} {r["year"] % 100:02d}'
    card = lambda t, val, d, warn=False: (f'      <div class="stat-card">\n        <div class="cap2">{t}</div>\n        <div class="v2">{val}</div>\n'
                                          f'        <div class="delta{" warn" if warn else ""}">{d}</div>\n      </div>')
    pct = lambda n: f"{n}<small>%</small>"
    seg = f"Segundo a NOAA ({fonte(s['prob'])})"
    nome_fase = {"nino": "El Niño", "nina": "La Niña", "neutro": "neutro"}
    cards = []
    if f == "neutro":
        cards.append(card(f"Pacífico hoje ({sigla(hoje)})", f"{com_sinal(v)}<small>°C</small>", "Neutro: sem El Niño nem La Niña"))
        if s["futuros"]:
            u = s["futuros"][min(2, len(s["futuros"]) - 1)]
            cards += [card(f"Chance de {NOME[k]} em {trimestre(u)}", pct(u[k]), seg) for k in ("nino", "nina")]
    else:
        nome, fem = NOME[f], f == "nina"
        cards.append(card(f"{nome} hoje ({sigla(hoje)})", f"{com_sinal(v)}<small>°C</small>",
                          f"Mar mais {'frio' if fem else 'quente'} que o normal: {nome} {forca(v)}, {s['ritmo']}", abs(v) >= FORTE))
        if s["continua"]:
            c, l = s["continua"]
            cards.append(card(f"Chance de continuar{' forte' if s['eh_forte'] else ''} em {trimestre(l)}", pct(c), seg))
        elif s["futuros"]:
            l = s["futuros"][0]
            cards.append(card(f"Chance de {nome} em {trimestre(l)}", pct(l[f]), seg))
        if s["viradas"]:
            k, l = s["viradas"][0]
            cards.append(card("Quando deve acabar", trimestre(l), f"{l[k]}% de chance de {'o mar ficar neutro' if k == 'neutro' else 'virar ' + nome_fase[k]}"))
        elif s["futuros"] and not (s["continua"] and s["continua"][1] is s["futuros"][-1]):
            l = s["futuros"][-1]
            cards.append(card(f"Chance de {nome} em {trimestre(l)}", pct(l[f]), "Trimestre mais distante da previsão"))
    dif = v - antes["roni"]
    if f != "neutro" and fase(antes["roni"]) == f:
        mais = abs(v) - abs(antes["roni"])
        mudou = (f"{'O' if f == 'nino' else 'A'} {NOME[f]} " + ("ganhou força" if mais > 0.05 else "perdeu força" if mais < -0.05 else "ficou estável") + " desde então")
    else:
        mudou = "O mar " + ("esquentou" if dif > 0.05 else "esfriou" if dif < -0.05 else "ficou estável") + " desde então"
    cards.append(card(f"Trimestre anterior ({sigla(antes)})", f'{com_sinal(antes["roni"])}<small>°C</small>', mudou))
    nota = {
        "nino": f'El Niño{" forte" if abs(v) >= FORTE else ""} costuma trazer <b>mais chuva no Sul do Brasil</b>, o que pode atrasar a colheita, '
                'e <b>inverno mais úmido no sul dos EUA</b>, o que importa para o algodão americano.',
        "nina": f'La Niña{" forte" if abs(v) >= FORTE else ""} costuma trazer <b>menos chuva no Sul do Brasil</b>, com risco para soja e milho, '
                'e <b>inverno mais seco no sul dos EUA</b>, o que importa para o algodão americano.',
        "neutro": "Sem El Niño nem La Niña, o efeito do Pacífico na chuva do Brasil fica <b>menos previsível</b>.",
    }[f]
    return ('<div class="status-strip">\n' + "\n".join(cards) + "\n    </div>", f'<p class="crop-note">{nota}</p>')


def _troca(html, padrao, novo, onde):
    html, n = re.subn(padrao, lambda m: m.group(1) + novo + m.group(2), html, count=1, flags=re.DOTALL)
    if n != 1:
        raise RuntimeError(f"não encontrei {onde}: a estrutura do HTML mudou")
    return html


def aplicar_na_pagina(html, s):
    html = _troca(html, r'(<div class="status-grid">\s*<div class="panel">\s*)<div class="alert-badge".*?(\s*<div class="gauge-labels">)', painel(s), "o painel de El Niño")
    return _troca(html, r'(<section id="page-b1".*?<div class="updated">).*?(</div>)', cabecalho(s), "o cabeçalho de Clima")
