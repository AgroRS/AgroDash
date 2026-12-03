import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "es-AR,es;q=0.9",
}

def get(url):
    resp = requests.get(url, headers=HEADERS, timeout=30)
    print(f"  status={resp.status_code} len={len(resp.content)}")
    return resp

print("===== informes-anteriores =====")
resp = get("https://www.bcr.com.ar/es/mercados/gea/seguimiento-de-cultivos/informes-anteriores")
soup = BeautifulSoup(resp.text, "html.parser")
for a in soup.find_all("a", href=True):
    href = a["href"]
    text = a.get_text(strip=True)
    if ".pdf" in href.lower() or "seguimiento" in href.lower():
        print(f"  LINK: {text!r} -> {href}")

print("===== baixando PDF mais recente (gea_997) =====")
resp = get("https://www.bcr.com.ar/sites/default/files/2026-11/gea_997_2026_11_26_0.pdf")
with open("/tmp/gea_997.pdf", "wb") as f:
    f.write(resp.content)
print("salvo em /tmp/gea_997.pdf, tamanho:", len(resp.content))

print("===== extraindo texto/tabelas do PDF =====")
import pdfplumber
with pdfplumber.open("/tmp/gea_997.pdf") as pdf:
    print(f"{len(pdf.pages)} páginas")
    for i, page in enumerate(pdf.pages):
        text = page.extract_text() or ""
        tables = page.extract_tables()
        if "siembra" in text.lower() or "cosecha" in text.lower() or "avance" in text.lower() or tables:
            print(f"--- página {i+1} ---")
            print(text[:1500])
            print(f"  {len(tables)} tabelas detectadas")
            for t in tables[:2]:
                for row in t[:8]:
                    print("    ROW:", row)
