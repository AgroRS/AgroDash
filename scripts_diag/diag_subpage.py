import requests
from bs4 import BeautifulSoup

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; dashagro-bot/0.1)"}
urls = [
    "https://www.gov.br/conab/pt-br/atuacao/informacoes-agropecuarias/safras/progresso-de-safra/acompanhamento-das-lavouras-10-08-a-16-08-26/acompanhamento-das-lavouras-10-08-a-16-08-26",
    "https://www.gov.br/conab/pt-br/atuacao/informacoes-agropecuarias/safras/progresso-de-safra/acompanhamento-das-lavouras-31-08-a-06-09-26/acompanhamento-das-lavouras-31-08-a-06-09-26",
    "https://www.gov.br/conab/pt-br/atuacao/informacoes-agropecuarias/safras/progresso-de-safra/acompanhamento-das-lavouras-12-10-a-18-10-26/acompanhamento-das-lavouras-05-10-a-11-10-26",
]
for url in urls:
    print("=====", url)
    resp = requests.get(url, headers=HEADERS, timeout=60)
    print("status", resp.status_code, "final url", resp.url)
    soup = BeautifulSoup(resp.text, "html.parser")
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if ".xlsx" in href.lower() or "colheita" in href.lower() or "fenologia" in href.lower():
            print("  LINK:", a.get_text(strip=True), "->", href)
