import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; dashagro-bot/0.1)"}
url = "https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/enso_advisory/ensodisc.shtml"
resp = requests.get(url, headers=HEADERS, timeout=30)
print("status", resp.status_code, "len", len(resp.text))
text = resp.text
# dump a raw text version stripped of most html tags for readability
import re
clean = re.sub(r"<[^>]+>", " ", text)
clean = re.sub(r"&nbsp;", " ", clean)
clean = re.sub(r"\s+", " ", clean)
print(clean[:6000])
