import requests
from bs4 import BeautifulSoup

HEADERS_FULL = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
    "Referer": "https://www.google.com/",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}

def try_get(url, headers=HEADERS_FULL):
    try:
        resp = requests.get(url, headers=headers, timeout=30, allow_redirects=True)
        print(f"  status={resp.status_code} final_url={resp.url} len={len(resp.content)}")
        return resp
    except Exception as e:
        print(f"  FALHOU: {e}")
        return None

print("===== BCBA com headers completos =====")
try_get("https://www.bolsadecereales.com/estimaciones-agricolas")

print("===== BCBA robots.txt =====")
try_get("https://www.bolsadecereales.com/robots.txt")

print("===== BCR /gea =====")
resp = try_get("https://www.bcr.com.ar/gea")
if resp and resp.status_code == 200:
    soup = BeautifulSoup(resp.text, "html.parser")
    print("title:", soup.title.string if soup.title else None)
    for a in soup.find_all("a", href=True):
        href = a["href"]
        text = a.get_text(strip=True)
        if ".pdf" in href.lower() or "gea" in href.lower():
            print(f"  LINK: {text!r} -> {href}")

print("===== BCR /es/mercados/gea-guia-estrategica-para-el-agro =====")
resp = try_get("https://www.bcr.com.ar/es/mercados/gea-guia-estrategica-para-el-agro")
if resp and resp.status_code == 200:
    soup = BeautifulSoup(resp.text, "html.parser")
    print("title:", soup.title.string if soup.title else None)
    for a in soup.find_all("a", href=True):
        href = a["href"]
        text = a.get_text(strip=True)
        if ".pdf" in href.lower() or "gea" in href.lower() or "informativo" in href.lower():
            print(f"  LINK: {text!r} -> {href}")
