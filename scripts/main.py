"""
Orquestrador — roda os fetchers habilitados, em ordem, sobre o mesmo
arquivo HTML. Cada fetcher é independente: se um falhar, os outros ainda
devem rodar (fica registrado no log do GitHub Actions, mas não trava tudo).

Roda sobre o dashboard completo (área de membros). O index.html da raiz é a
amostra grátis (só Bloco 1), regerada no fim a partir dele.

Uso:
    python scripts/main.py ../members/mig7lpqvfqpa36k5v3u8rc98/index.html
"""
import sys
import traceback

import fetch_clima
import fetch_clima_mapa
import fetch_hedge_funds
import fetch_oferta_demanda
import fetch_prices
import fetch_eua_condicoes
import fetch_conab
import generate_resumo
import build_amostra


def run_step(name, fn, path):
    print(f"\n=== {name} ===")
    try:
        fn(path)
        print(f"[{name}] OK")
        return True
    except Exception as e:
        print(f"[{name}] FALHOU: {e}")
        traceback.print_exc()
        return False


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "../members/mig7lpqvfqpa36k5v3u8rc98/index.html"

    results = {}
    try:
        print("SONDA 2027:", fetch_oferta_demanda.requests.get(fetch_oferta_demanda.PSD_BASE + "/psd/commodity/2222000/world/year/2027", headers=fetch_oferta_demanda.HEADERS, timeout=60).text[:300])
    except Exception as e:
        print("SONDA erro", type(e).__name__)
    results["clima"] = run_step(
        "clima (NOAA)",
        lambda p: fetch_clima.save_html(p, fetch_clima.update_html(p)),
        path,
    )
    results["mapa_clima"] = run_step(
        "mapa_clima (Open-Meteo · mapas regionais de chuva)",
        lambda p: fetch_clima_mapa.save_html(p, fetch_clima_mapa.update_html(p)),
        path,
    )
    results["hedge_funds"] = run_step(
        "hedge_funds (CFTC)",
        lambda p: fetch_hedge_funds.save_html(p, fetch_hedge_funds.update_html(p)),
        path,
    )
    results["oferta_demanda"] = run_step(
        "oferta_demanda (USDA/PSD)",
        lambda p: fetch_oferta_demanda.save_html(p, fetch_oferta_demanda.update_html(p)),
        path,
    )
    results["precos"] = run_step(
        "precos (CBOT/ICE/USD-BRL)",
        lambda p: fetch_prices.save_html(p, fetch_prices.update_html(p)),
        path,
    )
    results["eua_condicoes"] = run_step(
        "eua_condicoes (NASS)",
        lambda p: fetch_eua_condicoes.save_html(p, fetch_eua_condicoes.update_html(p)),
        path,
    )
    results["conab"] = run_step(
        "conab (Progresso de Safra · Brasil)",
        lambda p: fetch_conab.save_html(p, fetch_conab.update_html(p)),
        path,
    )
    # roda por último: depende dos dados que os fetchers acima acabaram de gravar
    results["resumo"] = run_step(
        "resumo (Leitura da semana)",
        lambda p: generate_resumo.save_html(p, generate_resumo.update_html(p)),
        path,
    )

    results["amostra"] = run_step(
        "amostra grátis (index.html da raiz)",
        build_amostra.update_sample,
        path,
    )

    print("\n=== Resumo ===")
    for k, v in results.items():
        print(f"  {k}: {'OK' if v else 'FALHOU'}")

    # sai com erro se TODOS falharam (evita commit vazio/sem sentido);
    # se só alguns falharam, ainda vale commitar o que funcionou
    if not any(results.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
