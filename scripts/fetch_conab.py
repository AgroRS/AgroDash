"""
Bloco 2 · Brasil (Conab) — atualiza BRA_NATIONAL / BRA_STATE_SNAPSHOT a
partir do Excel semanal "Plantio e Colheita" que a Conab publica em
  https://www.gov.br/conab/pt-br/atuacao/informacoes-agropecuarias/safras/progresso-de-safra

NÃO FAZ BACKFILL HISTÓRICO — só injeta a partir da semana mais recente
pra frente, a partir do que já existe no arquivo. Rodar com --dry-run
primeiro pra conferir o que seria escrito, sem gravar nada.

Como funciona (validado contra o arquivo real de 21-27/11/2026 via
GitHub Actions — ver diag_conab_discovery.yml, removido depois):
- A página de listagem é HTML estático, paginado (?b_start:int=N),
  mais recente primeiro — não precisa de JS/navegador.
- Cada semana tem uma subpágina "Acompanhamento das Lavouras - DD/MM a
  DD/MM/AA", com DOIS arquivos: "Fenologia das Lavouras ..." (não é o
  que queremos) e "Plantio e Colheita ..." (este sim).
- A planilha tem uma única aba ("Progresso de safra"), com blocos de
  cultura empilhados verticalmente, cada um assim:
    "{Cultura} - Safra {safra}"          <- início do bloco
    "(Esses N estados correspondem...)"  <- nota, ignorada
    "Semeadura" OU "Colheita*"           <- tipo de atividade
    "Estado" | "Semana até:" | ... | "Média 5 anos"   <- cabeçalho
    None | 2025 | 2026                                <- rótulo de ano
    None | <data ano passado> | <data sem.anterior> | <data sem.atual> | None
    <UF> | valor_ano_passado | valor_sem_anterior | valor_sem_atual | média_5a
    ... (uma linha por estado)
    "N estados" | ... | ... | valor_nacional_sem_atual | ...   <- agregado nacional
    (linha em branco, próximo bloco)
- Cada cultura pode ter só "Semeadura", só "Colheita*", ou os dois,
  dependendo do que está ativo naquela semana (ex.: em novembro,
  Algodão/Soja só mostram Semeadura; Trigo só mostra Colheita).
- O percentual já vem como fração (0–1), igual ao formato usado em
  BRA_NATIONAL/BRA_STATE_SNAPSHOT.
- A data de referência da semana atual é a da 3ª coluna de data (a
  mais recente das três) — NÃO é a mesma data do título da subpágina
  (ex.: subpágina "23/11 a 29/11" mas o dado em si é de "27/11").
"""
import re
import sys
import datetime
import argparse

import requests
from bs4 import BeautifulSoup
import openpyxl

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from inject_utils import load_html, save_html, replace_const, extract_const

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; dashagro-bot/0.1)"}
LISTING_URL = (
    "https://www.gov.br/conab/pt-br/atuacao/informacoes-agropecuarias"
    "/safras/progresso-de-safra"
)

# nome da cultura como aparece na planilha -> crop_stage usado em
# BRA_NATIONAL/BRA_STATE_SNAPSHOT. Culturas que não mapeiam pra nada
# (Arroz, Feijão, Milho 1ª, Trigo) são ignoradas — não são tracked hoje.
CROP_MAP = {
    "Algodão": "Algodão",
    "Soja": "Soja",
    "Milho 2ª": "Milho 2ª safra",
}

ACTIVITY_MAP = {
    "Semeadura": "Plantio",
    "Colheita": "Colheita",  # o "*" é removido antes de comparar
}

# A planilha da Conab usa nome do estado por extenso. O BRA_STATE_SNAPSHOT
# já existente usa DUAS convenções diferentes dependendo da cultura (ver
# renderStateBars/milho2Siglas no index.html): Soja e Algodão usam sigla de
# 2 letras como chave; Milho 2ª safra usa nome por extenso. Não mudamos a
# convenção existente (isso mexeria no JS de renderização) — só respeitamos
# cada uma na hora de gravar.
STATE_NAME_TO_UF = {
    "Rondônia": "RO", "Acre": "AC", "Amazonas": "AM", "Roraima": "RR",
    "Pará": "PA", "Amapá": "AP", "Tocantins": "TO", "Maranhão": "MA",
    "Piauí": "PI", "Ceará": "CE", "Rio Grande do Norte": "RN",
    "Paraíba": "PB", "Pernambuco": "PE", "Alagoas": "AL", "Sergipe": "SE",
    "Bahia": "BA", "Minas Gerais": "MG", "Espírito Santo": "ES",
    "Rio de Janeiro": "RJ", "São Paulo": "SP", "Paraná": "PR",
    "Santa Catarina": "SC", "Rio Grande do Sul": "RS",
    "Mato Grosso do Sul": "MS", "Mato Grosso": "MT", "Goiás": "GO",
    "Distrito Federal": "DF",
}
CROP_STAGES_USING_FULL_STATE_NAME = {"Milho 2ª safra|Plantio", "Milho 2ª safra|Colheita"}

CROP_HEADER_RE = re.compile(r"^(?P<crop>.+?)\s*-\s*Safra\s*(?P<season>\d{4}(?:/\d{2})?)\s*$")
NATIONAL_ROW_RE = re.compile(r"^\d+\s+estados?$", re.IGNORECASE)


def _get(url: str, tries: int = 4, timeout: int = 60) -> requests.Response:
    last_err = None
    for i in range(tries):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=timeout)
            if resp.status_code == 200 and resp.content:
                return resp
            last_err = RuntimeError(f"status={resp.status_code}")
        except requests.exceptions.RequestException as e:
            last_err = e
        if i < tries - 1:
            import time
            time.sleep(4 * (i + 1))
    raise last_err


def list_recent_entries(max_entries: int = 20) -> list:
    """Lista as subpáginas 'Acompanhamento das Lavouras - ...' mais
    recentes primeiro, paginando a listagem (?b_start:int=N, 20 por
    página — validado via diag_conab_listing.yml, removido depois).
    Retorna [(titulo, url_subpagina), ...]."""
    entries = []
    b_start = 0
    while len(entries) < max_entries:
        url = LISTING_URL if b_start == 0 else f"{LISTING_URL}?b_start:int={b_start}"
        resp = _get(url)
        soup = BeautifulSoup(resp.text, "html.parser")
        page_entries = [
            (a.get_text(strip=True), a["href"])
            for a in soup.find_all("a", href=True)
            if a.get_text(strip=True).startswith("Acompanhamento das Lavouras")
        ]
        if not page_entries:
            break
        entries.extend(page_entries)
        b_start += 20
    return entries[:max_entries]


def find_xlsx_in_subpage(subpage_url: str) -> str:
    """Acha o link do Excel 'Plantio e Colheita' dentro de uma subpágina
    'Acompanhamento das Lavouras - ...'. Nem toda semana expõe a URL
    terminando em '.xlsx' (semanas mais antigas servem o binário direto
    pela URL "canônica", sem extensão) — por isso casa pelo texto do
    link OU por 'plantio-e-colheita' estar no href, não pela extensão."""
    sub_resp = _get(subpage_url)
    sub_soup = BeautifulSoup(sub_resp.text, "html.parser")
    for a in sub_soup.find_all("a", href=True):
        href = a["href"]
        text = a.get_text(strip=True).lower()
        if "fenologia" in href.lower() or "fenologia" in text:
            continue
        if "plantio-e-colheita" in href.lower() or text.startswith("plantio e colheita"):
            return href
    raise RuntimeError(
        f"Não encontrei o arquivo 'Plantio e Colheita' na subpágina "
        f"{subpage_url!r} — o site pode ter mudado o nome do arquivo."
    )


def find_latest_xlsx_url() -> str:
    """Acha a URL do Excel 'Plantio e Colheita' da semana mais recente."""
    entries = list_recent_entries(1)
    if not entries:
        raise RuntimeError(
            "Não encontrei nenhum link 'Acompanhamento das Lavouras' na "
            f"página de listagem ({LISTING_URL}) — o site pode ter mudado."
        )
    _, latest_page = entries[0]
    return find_xlsx_in_subpage(latest_page)


def download_workbook(xlsx_url: str):
    resp = _get(xlsx_url)
    import io
    return openpyxl.load_workbook(io.BytesIO(resp.content), data_only=True)


def parse_progress_sheet(ws):
    """Retorna lista de dicts:
    {crop, season, activity, ref_date (datetime), national_pct, states: {UF: pct}}
    Um item por bloco (cultura+safra+atividade) encontrado na planilha,
    independente de mapear pra algo que a gente usa — filtragem pro que
    a gente usa de fato acontece em quem chama isso.
    """
    rows = list(ws.iter_rows(values_only=True))
    blocks = []
    i = 0
    n = len(rows)
    while i < n:
        col_b = rows[i][1] if len(rows[i]) > 1 else None
        m = CROP_HEADER_RE.match(col_b) if isinstance(col_b, str) else None
        if not m:
            i += 1
            continue

        crop, season = m.group("crop").strip(), m.group("season").strip()
        i += 1
        # pula a linha de nota "(Esses N estados...)", se presente
        if i < n and isinstance(rows[i][1], str) and rows[i][1].strip().startswith("("):
            i += 1

        # pode ter 1 ou 2 sub-blocos (Semeadura e/ou Colheita*) antes do
        # próximo cabeçalho de cultura
        while i < n:
            col_b = rows[i][1] if len(rows[i]) > 1 else None
            if not isinstance(col_b, str):
                i += 1
                continue
            activity_raw = col_b.strip().rstrip("*")
            if activity_raw not in ("Semeadura", "Colheita"):
                break  # não é um sub-bloco de atividade -> deve ser a próxima cultura

            # pula a própria linha "Semeadura"/"Colheita*"
            i += 1
            # linha de cabeçalho "Estado | Semana até: | ... | Média 5 anos"
            i += 1
            # linha de rótulo de ano (None, 2025, 2026, ...)
            i += 1
            # linha de datas de verdade
            date_row = rows[i]
            dates = [v for v in date_row if isinstance(v, datetime.datetime)]
            if not dates:
                raise RuntimeError(
                    f"Esperava uma linha de datas logo após o cabeçalho do "
                    f"bloco {crop!r}/{activity_raw!r}, mas não achei "
                    f"nenhuma data em {date_row!r} — formato da planilha "
                    f"pode ter mudado."
                )
            ref_date = max(dates)  # a mais recente das 3 = semana atual
            # índice da coluna cuja data é ref_date, pra saber de qual
            # coluna tirar o valor "semana atual" nas linhas de estado
            value_col = date_row.index(ref_date)
            i += 1

            states = {}
            national_pct = None
            while i < n:
                row = rows[i]
                label = row[1] if len(row) > 1 else None
                if label is None:
                    i += 1
                    break  # linha em branco = fim do sub-bloco
                if not isinstance(label, str):
                    i += 1
                    continue
                value = row[value_col] if value_col < len(row) else None
                if NATIONAL_ROW_RE.match(label.strip()):
                    national_pct = value
                    i += 1
                    break  # linha de agregado nacional = fim do sub-bloco
                states[label.strip()] = value
                i += 1

            blocks.append({
                "crop": crop,
                "season": season,
                "activity": activity_raw,
                "ref_date": ref_date,
                "national_pct": national_pct,
                "states": states,
            })
    return blocks


def week_label(ref_date: datetime.datetime) -> str:
    return ref_date.strftime("%d/%m")


def build_updates(blocks, bra_national: dict):
    """Filtra os blocos pro que a gente de fato usa, e valida que a
    semana já existe no molde de `labels` antes de aceitar (mesma regra
    de segurança do update_conab.py manual — nunca inventa posição)."""
    updates = []
    warnings = []
    for block in blocks:
        crop_key = CROP_MAP.get(block["crop"])
        if crop_key is None:
            continue  # cultura que a gente não acompanha (Arroz, Trigo, Milho 1ª, ...)
        activity_key = ACTIVITY_MAP.get(block["activity"])
        key = f"{crop_key}|{activity_key}"
        if key not in bra_national:
            warnings.append(f"chave {key!r} não existe em BRA_NATIONAL — ignorado")
            continue

        labels = bra_national[key]["labels"]
        week = week_label(block["ref_date"])
        if week not in labels:
            # a data de referência pode cair 1 dia antes/depois do rótulo
            # existente (ex.: Colheita de Algodão/Milho 2ª safra relatada
            # numa sexta, enquanto a grade de `labels` foi montada com
            # quinta) — tolera ±1 dia, mas só se achar exatamente UM
            # candidato em `labels`, pra nunca escolher posição ambígua
            # nem inventar uma nova.
            day_before = week_label(block["ref_date"] - datetime.timedelta(days=1))
            day_after = week_label(block["ref_date"] + datetime.timedelta(days=1))
            candidates = [d for d in (day_before, day_after) if d in labels]
            if len(candidates) == 1:
                warnings.append(
                    f"{key}: semana {week!r} (ref {block['ref_date'].date()}) "
                    f"não bate exato com labels — usando {candidates[0]!r} "
                    f"(±1 dia, único candidato sem ambiguidade)"
                )
                week = candidates[0]
            else:
                warnings.append(
                    f"{key}: semana {week!r} (ref {block['ref_date'].date()}) não "
                    f"está em labels — fora da janela esperada, ignorado (não "
                    f"inventa posição nova; se for legítimo, estender `labels` "
                    f"é decisão manual)"
                )
                continue

        use_full_name = key in CROP_STAGES_USING_FULL_STATE_NAME
        states = {}
        for state_name, v in block["states"].items():
            if v is None:
                continue
            state_key = state_name if use_full_name else STATE_NAME_TO_UF.get(state_name, state_name)
            states[state_key] = round(v * 100, 2)

        updates.append({
            "crop_stage": key,
            "season": block["season"],
            "week": week,
            "national_pct": round(block["national_pct"] * 100, 2) if block["national_pct"] is not None else None,
            "states": states,
        })
    return updates, warnings


def apply_updates(html_path: str, updates: list, dry_run: bool) -> tuple:
    html = load_html(html_path)
    bra_national = extract_const(html, "BRA_NATIONAL")
    bra_state = extract_const(html, "BRA_STATE_SNAPSHOT")

    applied = []
    for u in updates:
        key, season, week = u["crop_stage"], u["season"], u["week"]
        labels = bra_national[key]["labels"]
        idx = labels.index(week)
        series = bra_national[key]["series"]
        if season not in series:
            series[season] = [None] * len(labels)

        before = series[season][idx]
        series[season][idx] = u["national_pct"]
        applied.append((key, season, week, before, u["national_pct"]))

        if u["states"]:
            # substitui o dict inteiro (não faz merge) — a planilha da
            # Conab sempre traz todos os estados daquela cultura/atividade
            # a cada semana, então não tem "estado faltando" que precise
            # preservar do snapshot anterior; merge só deixaria chaves
            # órfãs de semanas antigas se os estados cobertos mudarem.
            bra_state[key] = {"year": f"{season} ({week})", "values": dict(u["states"])}

    if not dry_run:
        html = replace_const(html, "BRA_NATIONAL", bra_national)
        html = replace_const(html, "BRA_STATE_SNAPSHOT", bra_state)
        save_html(html_path, html)

    return applied, bra_national, bra_state


def update_html(html_path: str) -> str:
    """Busca o Excel mais recente da Conab e devolve o HTML já atualizado,
    SEM GRAVAR — mesmo padrão dos outros fetchers (fetch_clima.update_html
    etc.), pra plugar direto no main.py via
    `fetch_conab.save_html(p, fetch_conab.update_html(p))`.

    Levanta RuntimeError se nenhum bloco do Excel bater com uma chave/
    semana conhecida — main.py trata isso como falha desse step (não
    como "nada mudou, tudo bem"), porque normalmente tem pelo meno uma
    semana nova pra aplicar; se não tiver, é melhor investigar o aviso
    do que assumir silenciosamente que está tudo certo.
    """
    xlsx_url = find_latest_xlsx_url()
    print(f"[conab] arquivo mais recente: {xlsx_url}")
    wb = download_workbook(xlsx_url)
    ws = wb[wb.sheetnames[0]]
    blocks = parse_progress_sheet(ws)
    print(f"[conab] {len(blocks)} blocos de cultura/atividade encontrados")

    html = load_html(html_path)
    bra_national = extract_const(html, "BRA_NATIONAL")
    updates, warnings = build_updates(blocks, bra_national)
    for w in warnings:
        print(f"[conab] aviso: {w}")
    if not updates:
        raise RuntimeError(
            "Nenhuma atualização aplicável encontrada no Excel mais recente "
            "(ver avisos acima) — nada gravado."
        )

    applied, bra_national, bra_state = apply_updates(html_path, updates, dry_run=True)
    for key, season, week, before, after in applied:
        print(f"[conab] {key} | {season} | {week}: {before} -> {after}")

    html = replace_const(html, "BRA_NATIONAL", bra_national)
    html = replace_const(html, "BRA_STATE_SNAPSHOT", bra_state)
    return html


def backfill(html_path: str, weeks: int, dry_run: bool) -> list:
    """Varre as `weeks` semanas mais recentes da listagem da Conab (cada
    arquivo semanal cobre TODAS as culturas de uma vez) e aplica todas as
    atualizações que baterem com semanas já existentes em `labels` — usado
    pra preencher buracos no meio/início de uma série (ex.: safra nova com
    só a semana mais recente, ou colheita que parou no meio), sem inventar
    posição nova. Mesma regra de segurança do update_html de sempre."""
    entries = list_recent_entries(weeks)
    print(f"[conab] {len(entries)} semanas encontradas na listagem")

    all_blocks = []
    for title, subpage_url in reversed(entries):  # mais antiga primeiro, só pra log ficar em ordem
        try:
            xlsx_url = find_xlsx_in_subpage(subpage_url)
            wb = download_workbook(xlsx_url)
            ws = wb[wb.sheetnames[0]]
            blocks = parse_progress_sheet(ws)
            print(f"[conab] {title}: {len(blocks)} blocos ({xlsx_url})")
            all_blocks.extend(blocks)
        except Exception as e:
            print(f"[conab] aviso: falhou em {title!r} ({subpage_url}): {e}")

    html = load_html(html_path)
    bra_national = extract_const(html, "BRA_NATIONAL")
    updates, warnings = build_updates(all_blocks, bra_national)
    for w in warnings:
        print(f"[conab] aviso: {w}")

    applied, _, _ = apply_updates(html_path, updates, dry_run=dry_run)
    print(f"\n[conab] {'(dry-run, nada gravado)' if dry_run else 'GRAVADO'} — {len(applied)} pontos:")
    for key, season, week, before, after in applied:
        print(f"  {key} | {season} | {week}: {before} -> {after}")
    return applied


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("html_path", nargs="?", default="../members/mig7lpqvfqpa36k5v3u8rc98/index.html")
    parser.add_argument("--dry-run", action="store_true", help="não grava nada, só mostra o que faria")
    parser.add_argument("--xlsx", help="usar um arquivo .xlsx local em vez de baixar o mais recente (pra teste)")
    parser.add_argument("--backfill", type=int, metavar="N", help="varre as N semanas mais recentes da listagem (todas as culturas) pra preencher buracos, em vez de só a última")
    args = parser.parse_args()

    if args.backfill:
        backfill(args.html_path, args.backfill, args.dry_run)
        return

    if args.xlsx:
        wb = openpyxl.load_workbook(args.xlsx, data_only=True)
        source = args.xlsx
    else:
        xlsx_url = find_latest_xlsx_url()
        print(f"[conab] arquivo mais recente: {xlsx_url}")
        wb = download_workbook(xlsx_url)
        source = xlsx_url

    ws = wb[wb.sheetnames[0]]
    blocks = parse_progress_sheet(ws)
    print(f"[conab] {len(blocks)} blocos de cultura/atividade encontrados em {source}")

    html = load_html(args.html_path)
    bra_national = extract_const(html, "BRA_NATIONAL")
    updates, warnings = build_updates(blocks, bra_national)

    for w in warnings:
        print(f"[conab] aviso: {w}")

    print(f"\n[conab] {len(updates)} atualizações aplicáveis:")
    for u in updates:
        print(f"  {u['crop_stage']} | safra {u['season']} | semana {u['week']} "
              f"| nacional={u['national_pct']}% | {len(u['states'])} UFs")

    if not updates:
        print("[conab] nada pra aplicar — nenhum bloco bateu com uma chave/semana conhecida.")
        return

    applied, _, _ = apply_updates(args.html_path, updates, dry_run=args.dry_run)
    print(f"\n[conab] {'(dry-run, nada gravado)' if args.dry_run else 'GRAVADO'}:")
    for key, season, week, before, after in applied:
        print(f"  {key} | {season} | {week}: {before} -> {after}")


if __name__ == "__main__":
    main()
