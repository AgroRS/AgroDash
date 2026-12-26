"""Sondagem temporária (só leitura) do texto do WASDE."""
import re, fetch_oferta_demanda as o
t = o.fetch_wasde((2026, 12))
for title in ("U.S. Soybeans and Products", "U.S. Feed Grain", "U.S. Cotton Supply"):
    for m in re.finditer(re.escape(title), t):
        print("@@", m.start(), repr(t[m.start():m.start()+90]))
for m in re.finditer(r"[^\n]*(Price|Farm)[^\n]*", t):
    print("##", m.start(), repr(m.group(0)))
