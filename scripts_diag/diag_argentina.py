import requests
from bs4 import BeautifulSoup

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}

def try_get(url):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30, allow_redirects=True)
        print(f"  status={resp.status_code} final_url={resp.url} len={len(resp.content)}")
        return resp
    except Exception as e:
        print(f"  FALHOU: {e}")
        return None

print("===== BCBA home =====")
try_get("https://www.bolsadecereales.com")

print("===== BCBA estimaciones-agricolas =====")
resp = try_get("https://www.bolsadecereales.com/estimaciones-agricolas")
if resp and resp.status_code == 200:
    soup = BeautifulSoup(resp.text, "html.parser")
    print("title:", soup.title.string if soup.title else None)
    for a in soup.find_all("a", href=True)[:80]:
        text = a.get_text(strip=True)
        href = a["href"]
        if text or ".pdf" in href.lower() or ".xls" in href.lower() or "panorama" in href.lower():
            print(f"  LINK: {text!r} -> {href}")

print("===== BCR home =====")
try_get("https://www.bcr.com.ar")

print("===== BCR informativo semanal (busca) =====")
resp = try_get("https://www.bcr.com.ar/es/mercados/gea-guia-estrategica-para-el-agro/novedades-gea/informativo-semanal")
if resp and resp.status_code == 200:
    soup = BeautifulSoup(resp.text, "html.parser")
    print("title:", soup.title.string if soup.title else None)
    for a in soup.find_all("a", href=True)[:80]:
        text = a.get_text(strip=True)
        href = a["href"]
        if text or ".pdf" in href.lower() or ".xls" in href.lower():
            print(f"  LINK: {text!r} -> {href}")
