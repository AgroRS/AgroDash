import requests
from bs4 import BeautifulSoup
import re

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; dashagro-bot/0.1)"}
LISTING_URL = "https://www.gov.br/conab/pt-br/atuacao/informacoes-agropecuarias/safras/progresso-de-safra"

resp = requests.get(LISTING_URL, headers=HEADERS, timeout=60)
print("status", resp.status_code, "len", len(resp.text))
soup = BeautifulSoup(resp.text, "html.parser")

entries = []
for a in soup.find_all("a", href=True):
    text = a.get_text(strip=True)
    if text.startswith("Acompanhamento das Lavouras"):
        entries.append((text, a["href"]))

print(f"{len(entries)} entries on this page")
for t, h in entries[:5]:
    print(" FIRST:", t, h)
for t, h in entries[-5:]:
    print(" LAST:", t, h)

# look for pagination links
pag_links = set()
for a in soup.find_all("a", href=True):
    href = a["href"]
    if "b_start" in href or "batch" in href.lower():
        pag_links.add(href)
print("pagination-ish links:", pag_links)

# look for a "navigation" / "listing-batch" div
for cls in ["listing-batch", "pagination", "batching"]:
    divs = soup.find_all(attrs={"class": cls})
    print(f"class={cls}: {len(divs)} found")
    for d in divs[:1]:
        print(d.prettify()[:2000])
