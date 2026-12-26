"""
Bloco 1 · Clima — mapas regionais de chuva prevista (camada produtor).

MVP sem zoom livre: gera um PNG por praça-piloto, cada um cobrindo uma
malha fixa de pontos ao redor da cidade de referência (sem pan/zoom
interativo — decisão tomada com o usuário depois de confirmar que o
mapa oficial do INMET não aceita embed, ver commits anteriores).

Fonte de dado: Open-Meteo (https://open-meteo.com), gratuita e sem
chave. NÃO é o GRIB bruto do INMET/CPTEC — testamos e o acesso público
a isso está fechado hoje (FTP do INMET exige login; o único caminho
HTTP do CPTEC encontrado em pesquisa, Eta15km/embrapa, devolve 404).
Open-Meteo reempacota modelos internacionais (ECMWF/GFS/ICON etc.) por
ponto lat/lon; aqui simulamos a visão espacial consultando uma malha de
pontos em vez de um único ponto por cidade.

Limite físico, não só de fonte: habilidade de previsão cai muito depois
de ~7-10 dias — por isso o acumulado é sobre os próximos 7 dias, não 15.

Uso:
    python scripts/fetch_clima_mapa.py [dir_de_saida]
"""
import calendar
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

import contextily as cx
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from inject_utils import load_html, save_html, replace_const, extract_const  # noqa: E402
import matplotlib
matplotlib.use("Agg")
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
from scipy.interpolate import griddata
from scipy.ndimage import gaussian_filter

GRID_RES = 300j     # resolução da malha de interpolação (quanto maior, mais fluida a linha)
SMOOTH_SIGMA = 6     # desvio padrão do suavizador gaussiano, em "pixels" da malha

# Esri World Imagery via contextily: satélite gratuito, sem chave.
# Google Maps/Earth e Bing exigiriam chave de API paga com limite de uso —
# Esri é o padrão livre equivalente pra esse tipo de fundo de mapa.
SATELLITE_SOURCE = cx.providers.Esri.WorldImagery

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_API_URL = "https://archive-api.open-meteo.com/v1/archive"  # ERA5, grátis, sem chave, desde 1940

MESH_N = 5        # pontos por lado (5x5 = 25 pontos por praça)
MESH_STEP = 0.4   # graus entre pontos (~44 km)
FORECAST_DAYS = 7  # limite de habilidade de previsão razoável

# Praças onde o Rabobank tem agência — escolhidas como proxy de regiões
# agrícolas relevantes (decisão do usuário).
PRACAS = [
    {"id": "balsas_ma", "nome": "Balsas (MA)", "lat": -7.5325, "lon": -46.0357},
    {"id": "lem_ba", "nome": "LEM (BA)", "lat": -12.0950, "lon": -45.7986},
    {"id": "palmas_to", "nome": "Palmas (TO)", "lat": -10.1689, "lon": -48.3317},
    {"id": "rio_verde_go", "nome": "Rio Verde (GO)", "lat": -17.7944, "lon": -50.9281},
    {"id": "sorriso_mt", "nome": "Sorriso (MT)", "lat": -12.5453, "lon": -55.7217},
    {"id": "lucas_rio_verde_mt", "nome": "Lucas do Rio Verde (MT)", "lat": -13.0547, "lon": -55.9114},
    {"id": "campo_novo_parecis_mt", "nome": "Campo Novo do Parecis (MT)", "lat": -13.6750, "lon": -57.8900},
    {"id": "rondonopolis_mt", "nome": "Rondonópolis (MT)", "lat": -16.4673, "lon": -54.6372},
    {"id": "chapadao_sul_ms", "nome": "Chapadão do Sul (MS)", "lat": -18.7917, "lon": -52.6263},
    {"id": "dourados_ms", "nome": "Dourados (MS)", "lat": -22.2211, "lon": -54.8056},
    {"id": "aracatuba_sp", "nome": "Araçatuba (SP)", "lat": -21.2089, "lon": -50.4328},
    {"id": "ribeirao_preto_sp", "nome": "Ribeirão Preto (SP)", "lat": -21.1775, "lon": -47.8103},
    {"id": "uberlandia_mg", "nome": "Uberlândia (MG)", "lat": -18.9186, "lon": -48.2772},
    {"id": "guarapuava_pr", "nome": "Guarapuava (PR)", "lat": -25.3907, "lon": -51.4625},
    {"id": "brasilia_df", "nome": "Brasília (DF)", "lat": -15.7939, "lon": -47.8828},
]


def build_mesh(center_lat, center_lon, n=MESH_N, step=MESH_STEP):
    half = n // 2
    lats, lons = [], []
    for i in range(n):
        for j in range(n):
            lats.append(round(center_lat + (i - half) * step, 4))
            lons.append(round(center_lon + (j - half) * step, 4))
    return lats, lons


def fetch_mesh_precip(lats, lons, forecast_days=FORECAST_DAYS):
    params = {
        "latitude": ",".join(str(v) for v in lats),
        "longitude": ",".join(str(v) for v in lons),
        "daily": "precipitation_sum",
        "forecast_days": forecast_days,
        "timezone": "America/Sao_Paulo",
    }
    url = OPEN_METEO_URL + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = json.loads(resp.read())
    if isinstance(data, dict):  # API devolve objeto único se só 1 ponto for pedido
        data = [data]
    return data


DAILY_PAST_DAYS = 7      # histórico já realizado (dias antes de hoje)
DAILY_FORECAST_DAYS = 7  # projeção (hoje + próximos dias)


def fetch_daily_series(lat, lon, past_days=DAILY_PAST_DAYS, forecast_days=DAILY_FORECAST_DAYS):
    """
    Série diária de chuva (mm) num único ponto — pro gráfico de barras
    histórico+projeção (não usa a malha, que é só pro mapa espacial).
    Open-Meteo marca os `past_days` dias antes de hoje como observado
    (realizado); hoje em diante é modelo/previsão (projeção).
    """
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "precipitation_sum",
        "past_days": past_days,
        "forecast_days": forecast_days,
        "timezone": "America/Sao_Paulo",
    }
    url = OPEN_METEO_URL + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = json.loads(resp.read())
    dates = data["daily"]["time"]
    vals = data["daily"]["precipitation_sum"]
    series = []
    for i, (d, v) in enumerate(zip(dates, vals)):
        series.append({
            "date": d,
            "mm": None if v is None else round(v, 1),
            "realizado": i < past_days,
        })
    return series


def accumulated_precip(point_data):
    vals = point_data["daily"]["precipitation_sum"]
    return sum(v for v in vals if v is not None)


# ---- comparação com a safra: acumulado mensal vs. média histórica ----
#
# A API de previsão (api.open-meteo.com) só cobre uns 92 dias de passado
# (past_days), insuficiente pra cobrir a safra inteira (set→mai, 7-8
# meses). Pra isso usamos a Historical Weather API do Open-Meteo
# (archive-api.open-meteo.com, reanálise ERA5 + blend com modelo recente
# pros últimos dias — testamos e não tem atraso perceptível até "hoje").

HISTORICO_ANOS = 30               # janela da "normal climatológica" (padrão OMM)
HISTORICO_RECALCULO_DIAS = 300    # não recalcula os 30 anos a toda rodada; só ~1x/ano
SAFRA_MES_INICIO = 9              # safra começa em 15/set
SAFRA_DIA_INICIO = 15


def safra_inicio(hoje=None):
    """Data de início da safra vigente (15/set mais recente, hoje incluso)."""
    hoje = hoje or date.today()
    candidato = date(hoje.year, SAFRA_MES_INICIO, SAFRA_DIA_INICIO)
    if hoje >= candidato:
        return candidato
    return date(hoje.year - 1, SAFRA_MES_INICIO, SAFRA_DIA_INICIO)


def _fetch_archive_series(lat, lon, start_date, end_date):
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "precipitation_sum",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "timezone": "America/Sao_Paulo",
    }
    url = ARCHIVE_API_URL + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=60) as resp:
        data = json.loads(resp.read())
    return list(zip(data["daily"]["time"], data["daily"]["precipitation_sum"]))


def compute_climatologia_semanal(lat, lon, anos=HISTORICO_ANOS, ultimo_ano=None):
    """
    Média histórica de chuva por semana-da-safra (semana 1 = 15-21/set,
    semana 2 = 22-28/set, ...), usando os últimos `anos` anos completos.
    Cada ano histórico usa o SEU PRÓPRIO 15/set como referência da semana 1
    (não é semana-do-ano-calendário) — assim a safra de cada ano fica
    alinhada, mesmo cruzando a virada do ano. Um request só cobre o
    período inteiro (testado: 30 anos ~210KB, ~1s).
    """
    ultimo_ano = ultimo_ano or (date.today().year - 1)
    primeiro_ano = ultimo_ano - anos + 1
    # busca de 15/set do primeiro ano até ~1 ano de safra depois do último,
    # pra cobrir uma safra inteira (set→ago) de cada um dos `anos` anos.
    serie = _fetch_archive_series(
        lat, lon,
        date(primeiro_ano, SAFRA_MES_INICIO, SAFRA_DIA_INICIO),
        date(ultimo_ano + 1, SAFRA_MES_INICIO, SAFRA_DIA_INICIO) - timedelta(days=1),
    )
    soma_semana_ano = {}  # {(ano_safra, semana): total_mm}
    for d, v in serie:
        if v is None:
            continue
        dt = date.fromisoformat(d)
        ano_safra = dt.year if (dt.month, dt.day) >= (SAFRA_MES_INICIO, SAFRA_DIA_INICIO) else dt.year - 1
        semana = (dt - date(ano_safra, SAFRA_MES_INICIO, SAFRA_DIA_INICIO)).days // 7 + 1
        chave = (ano_safra, semana)
        soma_semana_ano[chave] = soma_semana_ano.get(chave, 0.0) + v
    anos_safra = range(primeiro_ano, ultimo_ano + 1)
    max_semana = max((s for (_, s) in soma_semana_ano), default=0)
    por_semana = {}
    for semana in range(1, max_semana + 1):
        valores = [soma_semana_ano[(a, semana)] for a in anos_safra if (a, semana) in soma_semana_ano]
        por_semana[str(semana)] = round(sum(valores) / len(valores), 1) if valores else None
    return {
        "anos": anos,
        "periodo": f"{primeiro_ano}-{ultimo_ano}",
        "calculado_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "por_semana": por_semana,
    }


def _semana_da_safra(d, inicio):
    """`d` e `inicio` são `date`. Semana 1 = inicio..inicio+6d."""
    return (d - inicio).days // 7 + 1


def _bucket_por_semana(serie_datas_valores, inicio):
    """serie_datas_valores: lista de (data_iso, mm). Retorna {semana_num: mm_somado}."""
    buckets = {}
    for d, v in serie_datas_valores:
        if v is None:
            continue
        semana = _semana_da_safra(date.fromisoformat(d), inicio)
        buckets[semana] = buckets.get(semana, 0.0) + v
    return {k: round(v, 1) for k, v in buckets.items()}


def fetch_safra_semanal(lat, lon, inicio):
    """
    Acumulado semanal da safra vigente: realizado (archive API, inicio→hoje)
    + projeção (forecast API, próximos 7 dias, sem contar hoje de novo).
    Retorna {semana_num (str): {'realizado_mm':.., 'projecao_mm':..}}.
    """
    hoje = date.today()
    realizado_serie = _fetch_archive_series(lat, lon, inicio, hoje)
    realizado_por_semana = _bucket_por_semana(realizado_serie, inicio)

    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "precipitation_sum",
        "past_days": 0,
        "forecast_days": 8,  # hoje + 7; descarta índice 0 (hoje já contado acima)
        "timezone": "America/Sao_Paulo",
    }
    url = OPEN_METEO_URL + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as resp:
        fdata = json.loads(resp.read())
    futuro = list(zip(fdata["daily"]["time"], fdata["daily"]["precipitation_sum"]))[1:]
    projecao_por_semana = _bucket_por_semana(futuro, inicio)

    semanas = sorted(set(realizado_por_semana) | set(projecao_por_semana))
    return {
        str(s): {
            "realizado_mm": realizado_por_semana.get(s, 0.0),
            "projecao_mm": projecao_por_semana.get(s, 0.0),
        }
        for s in semanas
    }


def nice_levels(top, target_n=6):
    """Níveis 'redondos' (tipo mapa topográfico) em vez de divisão linear crua."""
    if top <= 0:
        return np.array([0, 1])
    raw_step = top / target_n
    magnitude = 10 ** math.floor(math.log10(raw_step))
    for m in (1, 2, 2.5, 5, 10):
        step = m * magnitude
        if raw_step <= step:
            break
    return np.arange(0, top + step, step)


# cores do painel (variáveis --ocean-panel, --foam e --foam-dim do HTML)
# YlGnBu sem o terço mais escuro, que some sobre a imagem de satélite
CORES_CHUVA = matplotlib.colors.LinearSegmentedColormap.from_list(
    "chuva", matplotlib.colormaps["YlGnBu"](np.linspace(0, 0.62, 128)))
COR_FUNDO, COR_TEXTO, COR_TEXTO_FRACO = "#122f44", "#e8f1f3", "#9fb4bf"


def _grau(v, sufixo):
    """-50.9 -> '50,9°O' (longitude) / -17.8 -> '17,8°S' (latitude)."""
    return f"{abs(v):.1f}".replace(".", ",") + "°" + sufixo


def render_map(praca, lats, lons, accum_mm, out_path, background="satellite"):
    """
    Estilo final: isoietas (sem preenchimento, só linhas — grossas nos
    níveis "redondos" com rótulo, finas nos intermediários) sobre um
    fundo. background="satellite" usa imagem de satélite (Esri World
    Imagery) por trás das linhas; background="none" deixa um fundo
    neutro (útil só pra comparar/testar o estilo das linhas isolado).
    """
    lat_arr = np.array(lats)
    lon_arr = np.array(lons)
    val_arr = np.array(accum_mm)

    grid_lat, grid_lon = np.mgrid[
        lat_arr.min():lat_arr.max():GRID_RES,
        lon_arr.min():lon_arr.max():GRID_RES,
    ]
    grid_val = griddata((lat_arr, lon_arr), val_arr, (grid_lat, grid_lon), method="cubic")
    # cubic deixa buraco (NaN) fora do casco convexo dos pontos; preenche
    # com "nearest" antes de suavizar pra não cortar a malha no gaussian_filter
    grid_val_nearest = griddata((lat_arr, lon_arr), val_arr, (grid_lat, grid_lon), method="nearest")
    grid_val = np.where(np.isnan(grid_val), grid_val_nearest, grid_val)
    grid_val = gaussian_filter(grid_val, sigma=SMOOTH_SIGMA)

    top = max(float(val_arr.max()), 1.0)
    levels_fill = np.linspace(0, top, 12)   # gradiente suave de fundo (só no modo satélite)
    levels_major = nice_levels(top)         # poucas linhas "redondas" com rótulo
    major_step = levels_major[1] - levels_major[0] if len(levels_major) > 1 else top
    levels_minor = np.arange(major_step / 2, top, major_step)  # intermediárias, sem rótulo

    # Posição dos eixos definida manualmente, em polegadas absolutas (em vez
    # de tight_layout + fig.colorbar(ax=ax) automático + figsize quadrado
    # fixo): isso evita o desperdício que acontecia antes — como o mapa tem
    # aspect="equal" e a malha lat/lon é ~quadrada, reservar uma caixa larga
    # demais só sobra espaço em branco (metade pra cada lado, já que o
    # ajuste de aspect centraliza o resultado). Em vez disso, a figura é
    # dimensionada para que a caixa reservada pro mapa já seja ~quadrada:
    # MAP_SIDE_IN de lado, mais as margens mínimas que cada rótulo precisa.
    MAP_SIDE_IN = 5.3
    LEFT_IN, RIGHT_IN, BOTTOM_IN = 0.52, 0.22, 0.38       # rótulos de lat/lon
    TITLE_IN, CBAR_LABEL_IN, CBAR_IN, CBAR_TICKS_IN, CBAR_GAP_IN = 0.2, 0.13, 0.15, 0.16, 0.09
    DPI = 150

    top_chrome_in = TITLE_IN + CBAR_LABEL_IN + CBAR_IN + CBAR_TICKS_IN + CBAR_GAP_IN
    fig_w_in = LEFT_IN + MAP_SIDE_IN + RIGHT_IN
    fig_h_in = top_chrome_in + MAP_SIDE_IN + BOTTOM_IN
    fig = plt.figure(figsize=(fig_w_in, fig_h_in), dpi=DPI, facecolor=COR_FUNDO)

    map_left = LEFT_IN / fig_w_in
    map_right = 1 - RIGHT_IN / fig_w_in
    map_bottom = BOTTOM_IN / fig_h_in
    map_top = 1 - top_chrome_in / fig_h_in

    ax = fig.add_axes([map_left, map_bottom, map_right - map_left, map_top - map_bottom])
    ax.set_xlim(lon_arr.min(), lon_arr.max())
    ax.set_ylim(lat_arr.min(), lat_arr.max())

    if background == "satellite":
        # crs="EPSG:4326" deixa o contextily reprojetar os tiles pra lat/lon,
        # que é o sistema que já usamos nos eixos. Sem contourf de
        # preenchimento — só as linhas de isoieta por cima do satélite.
        cx.add_basemap(ax, crs="EPSG:4326", source=SATELLITE_SOURCE, attribution=False)
    else:
        ax.set_facecolor("#fbfbf8")
        ax.grid(True, linewidth=0.4, color="#dddddd", zorder=0)

    # mappable só pra colorbar — não depende de ter desenhado preenchimento
    # (no modo "none" não tem contourf visível, mas a escala de cor continua)
    norm = matplotlib.colors.Normalize(vmin=levels_fill.min(), vmax=levels_fill.max())
    sm = matplotlib.cm.ScalarMappable(norm=norm, cmap=CORES_CHUVA)
    sm.set_array([])

    # linhas intermediárias (finas, sem rótulo) — dão referência de gradiente
    # entre um nível "redondo" e outro, sem precisar de preenchimento
    if len(levels_minor) > 0:
        ax.contour(
            grid_lon, grid_lat, grid_val, levels=levels_minor, cmap=CORES_CHUVA,
            linewidths=0.8, alpha=0.8, vmin=levels_fill.min(), vmax=levels_fill.max(),
        )

    # linhas "redondas" grossas, com rótulo em mm — o balizamento principal
    cs = ax.contour(
        grid_lon, grid_lat, grid_val, levels=levels_major, cmap=CORES_CHUVA,
        linewidths=1.8, vmin=levels_fill.min(), vmax=levels_fill.max(),
    )
    labels = ax.clabel(cs, inline=True, fontsize=9, fmt=lambda v: f"{v:g} mm".replace(".", ","))
    for t in labels:
        t.set_color("white")
        t.set_path_effects([pe.withStroke(linewidth=2.5, foreground=COR_FUNDO)])

    point_color = "white" if background == "satellite" else "#555555"
    ax.scatter(lon_arr, lat_arr, s=10, c=point_color, edgecolors="#333333", linewidths=0.5, alpha=0.7)
    ax.scatter(
        [praca["lon"]], [praca["lat"]],
        s=160, marker="*", c="#e8734a", edgecolors="white", linewidths=1.2, zorder=5,
    )
    # todas as praças ficam a oeste e ao sul: o sufixo dispensa o título do eixo
    ax.xaxis.set_major_formatter(lambda v, _: _grau(v, "O"))
    ax.yaxis.set_major_formatter(lambda v, _: _grau(v, "S"))
    ax.tick_params(axis="both", labelsize=8, colors=COR_TEXTO_FRACO)
    for borda in ax.spines.values():
        borda.set_color(COR_TEXTO_FRACO)
    ax.set_aspect("equal")
    # colorbar horizontal, entre o título e o mapa — mais compacta que a
    # vertical ao lado (que "roubava" largura do mapa sem ganhar muito em
    # troca) e deixa o mapa em si maior na figura.
    cax = fig.add_axes([map_left, map_top + (CBAR_GAP_IN + CBAR_TICKS_IN) / fig_h_in, map_right - map_left, CBAR_IN / fig_h_in])
    cbar = fig.colorbar(sm, cax=cax, orientation="horizontal")
    cbar.ax.xaxis.set_major_formatter(lambda v, _: f"{v:g}".replace(".", ","))
    cbar.ax.tick_params(labelsize=8, colors=COR_TEXTO_FRACO)
    cbar.outline.set_edgecolor(COR_TEXTO_FRACO)
    cax.set_title("mm acumulados", fontsize=8, pad=3, color=COR_TEXTO)
    if background == "satellite":
        ax.text(
            0.01, 0.01, "Imagem: Esri World Imagery",
            transform=ax.transAxes, fontsize=6, color="white",
            ha="left", va="bottom",
            bbox=dict(facecolor="black", alpha=0.4, pad=1, linewidth=0),
        )
    fig.suptitle(
        f"{praca['nome']} — chuva acumulada prevista (próx. {FORECAST_DAYS} dias)",
        fontsize=11, color=COR_TEXTO, x=(map_left + map_right) / 2, y=1 - (TITLE_IN * 0.35) / fig_h_in,
    )
    fig.savefig(out_path, facecolor=COR_FUNDO)
    plt.close(fig)


MAPS_SUBDIR = "mapas_clima"  # dentro do diretório do index.html do membro


def generate_maps(out_dir, background="satellite", attempts=3):
    """
    Cada praça é isolada: timeout/erro transitório (comum na busca dos
    tiles de satélite, que faz várias requisições pequenas) não deve
    derrubar as outras 4. Tenta algumas vezes por praça antes de desistir
    dela; só levanta erro pro chamador se NENHUMA praça gerou mapa.

    Retorna {praca_id: {"min_mm":..., "max_mm":...}} só das que deram certo
    (uma praça que falhou simplesmente não entra no dict — o PNG antigo
    dela, se existir, fica como estava).
    """
    os.makedirs(out_dir, exist_ok=True)
    results = {}
    for praca in PRACAS:
        out_path = os.path.join(out_dir, f"mapa_chuva_{praca['id']}.png")
        last_err = None
        for attempt in range(1, attempts + 1):
            try:
                lats, lons = build_mesh(praca["lat"], praca["lon"])
                data = fetch_mesh_precip(lats, lons)
                accum = [accumulated_precip(d) for d in data]
                render_map(praca, lats, lons, accum, out_path, background=background)
                print(f"[{praca['nome']}] OK -> {out_path} (acumulado min={min(accum):.1f}mm max={max(accum):.1f}mm)")
                results[praca["id"]] = {"min_mm": round(min(accum), 1), "max_mm": round(max(accum), 1)}
                last_err = None
                break
            except Exception as e:
                last_err = e
                print(f"[{praca['nome']}] tentativa {attempt}/{attempts} falhou: {e}")
                if attempt < attempts:
                    time.sleep(5 * attempt)
        if last_err is not None:
            print(f"[{praca['nome']}] FALHOU (mapa anterior, se existir, foi mantido): {last_err}")

    if not results:
        raise RuntimeError("nenhuma das 5 praças gerou mapa — ver erros acima")
    return results


WEEKLY_WEEKDAY = 0  # 0 = segunda-feira (UTC)


def _deve_rodar_hoje():
    """
    Cadência própria desse fetcher: 1x/semana (não 3x/semana como o
    resto do pipeline), porque as imagens com satélite pesam ~10x mais
    que os dados em texto/JSON dos outros blocos — rodar só 1x/semana
    reduz o crescimento do histórico do git.
    Disparo manual (workflow_dispatch) ignora a cadência, pra facilitar teste.
    """
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        return True
    return datetime.now(timezone.utc).weekday() == WEEKLY_WEEKDAY


def _climatologia_esta_velha(entrada):
    if entrada is None:
        return True
    try:
        calc_em = datetime.strptime(entrada["calculado_em"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (KeyError, ValueError):
        return True
    return (datetime.now(timezone.utc) - calc_em).days >= HISTORICO_RECALCULO_DIAS


def _com_retry(fn, tentativas=3, espera_base=5):
    """Repete `fn()` em caso de falha transitória (rate limit, timeout de rede)."""
    ultimo_erro = None
    for tentativa in range(1, tentativas + 1):
        try:
            return fn()
        except Exception as e:
            ultimo_erro = e
            if tentativa < tentativas:
                time.sleep(espera_base * tentativa)
    raise ultimo_erro


def update_html(html_path):
    html = load_html(html_path)
    meta = extract_const(html, "MAPA_CLIMA_META")
    diario = extract_const(html, "MAPA_CLIMA_DIARIO")
    climatologia = extract_const(html, "MAPA_CLIMA_CLIMATOLOGIA")
    safra = extract_const(html, "MAPA_CLIMA_SAFRA")
    inicio_safra = safra_inicio()
    safra["inicio"] = inicio_safra.isoformat()
    safra.setdefault("pracas", {})

    # série diária (histórico + projeção) é leve — só JSON, não imagem —
    # então roda toda vez (mesma cadência 3x/semana do resto do pipeline),
    # mesmo quando o mapa (pesado) não roda nesse dia.
    for praca in PRACAS:
        try:
            diario[praca["id"]] = _com_retry(lambda p=praca: fetch_daily_series(p["lat"], p["lon"]))
        except Exception as e:
            print(f"[{praca['nome']}] série diária FALHOU (mantém a anterior): {e}")

        # climatologia de 30 anos é um request pesado e não muda de uma
        # rodada pra outra — só recalcula se faltando ou velha. Com 15
        # praças em sequência, dá pra bater rate limit do Open-Meteo —
        # por isso o retry com backoff e uma pausa curta entre praças.
        if _climatologia_esta_velha(climatologia.get(praca["id"])):
            try:
                climatologia[praca["id"]] = _com_retry(
                    lambda p=praca: compute_climatologia_semanal(p["lat"], p["lon"]), tentativas=4, espera_base=10
                )
                print(f"[{praca['nome']}] climatologia de {HISTORICO_ANOS} anos (re)calculada")
            except Exception as e:
                print(f"[{praca['nome']}] climatologia FALHOU (mantém a anterior, se houver): {e}")
            time.sleep(3)

        # acumulado da safra vigente (realizado + projeção) — leve, roda toda vez
        try:
            safra["pracas"][praca["id"]] = _com_retry(
                lambda p=praca: fetch_safra_semanal(p["lat"], p["lon"], inicio_safra), tentativas=4, espera_base=10
            )
        except Exception as e:
            print(f"[{praca['nome']}] acumulado da safra FALHOU (mantém o anterior): {e}")

    if _deve_rodar_hoje():
        out_dir = os.path.join(os.path.dirname(os.path.abspath(html_path)), MAPS_SUBDIR)
        try:
            results = generate_maps(out_dir)
            for praca_id, stats in results.items():
                meta["pracas"][praca_id]["min_mm"] = stats["min_mm"]
                meta["pracas"][praca_id]["max_mm"] = stats["max_mm"]
            meta["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception as e:
            print(f"[mapa_clima] geração dos mapas FALHOU, mantendo os PNGs antigos: {e}")
    else:
        print("[mapa_clima] cadência semanal do mapa (só segunda-feira UTC) — hoje não é o dia; mapa mantido, série diária atualizada normalmente.")

    html = replace_const(html, "MAPA_CLIMA_META", meta)
    html = replace_const(html, "MAPA_CLIMA_DIARIO", diario)
    html = replace_const(html, "MAPA_CLIMA_CLIMATOLOGIA", climatologia)
    html = replace_const(html, "MAPA_CLIMA_SAFRA", safra)
    return html


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "."
    background = sys.argv[2] if len(sys.argv) > 2 else "satellite"
    generate_maps(out_dir, background=background)


if __name__ == "__main__":
    main()
