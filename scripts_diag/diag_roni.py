import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; dashagro-bot/0.1)"}

urls = [
    "https://www.cpc.ncep.noaa.gov/data/indices/",
    "https://www.cpc.ncep.noaa.gov/data/indices/RONI.ascii.txt",
    "https://www.cpc.ncep.noaa.gov/data/indices/roni.ascii.txt",
    "https://www.cpc.ncep.noaa.gov/data/indices/Rnino34.ascii.txt",
    "https://www.cpc.ncep.noaa.gov/data/indices/rnino34.ascii.txt",
    "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt",
]
for url in urls:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
        print(f"===== {url}")
        print(f"  status={resp.status_code} len={len(resp.text)}")
        if resp.status_code == 200:
            lines = resp.text.strip().split("\n")
            print("  first 5 lines:")
            for l in lines[:5]:
                print("   ", l)
            print("  last 5 lines:")
            for l in lines[-5:]:
                print("   ", l)
    except Exception as e:
        print(f"===== {url}\n  FALHOU: {e}")
