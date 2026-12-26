"""
Regera a amostra grátis (index.html da raiz) a partir do Bloco 1 da área de
membros, pra vitrine nunca ficar com dado mais velho que o produto. Só o
conteúdo do bloco, o script e a base visual são copiados; cabeçalho, CTAs e o
resto do CSS são da própria amostra. O mapa regional de chuva é exclusivo de assinantes.
"""
import re
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from inject_utils import load_html, save_html

SECTION_OPEN = '<section id="page-b1" class="dashagro-page" style="display:{};">'
BASE = ("<!-- base:inicio", "<!-- base:fim -->")
MAP_HTML = ("  <!-- ===== CHUVA NA REGIÃO ===== -->", "  <!-- ===== STATUS ROW ===== -->")
MAP_JS = ("// ---- mapa regional de chuva", "\n})();\n</script>")
MAP_CONSTS = ("const MAPA_CLIMA_META", "function mesesTrimestre")


def _span(text, start, end, from_pos=0):
    i = text.index(start, from_pos)
    return i, text.index(end, i)


def _cut(text, markers):
    i, j = _span(text, *markers)
    return text[:i] + text[j:]


def build(members_html: str, sample_html: str) -> str:
    i, j = _span(members_html, SECTION_OPEN.format("none"), "</section>")
    section = _cut(members_html[i:j], MAP_HTML).replace(
        SECTION_OPEN.format("none"), SECTION_OPEN.format("block"), 1)

    # na amostra não há outras páginas para onde ir
    section = re.sub(r'<button type="button" class="prox".*?</button>', "<span>DashAgro</span>", section)

    i, j = _span(members_html, *BASE)
    base = members_html[i:j]
    i, j = _span(sample_html, *BASE)
    sample_html = sample_html[:i] + base + sample_html[j:]

    k = members_html.index("const RONI_SERIES")
    script_start = members_html.rindex("<script>", 0, k)
    script_end = members_html.index("</script>", k) + len("</script>")
    script = _cut(_cut(members_html[script_start:script_end], MAP_CONSTS), MAP_JS)

    i, j = _span(sample_html, SECTION_OPEN.format("block"), "</section>")
    sample_html = sample_html[:i] + section + sample_html[j:]
    s = sample_html.rindex("<script>")
    e = sample_html.index("</script>", s) + len("</script>")
    return sample_html[:s] + script + sample_html[e:]


def update_sample(members_path: str) -> None:
    sample_path = members_path.split("members/")[0] + "index.html"
    save_html(sample_path, build(load_html(members_path), load_html(sample_path)))


if __name__ == "__main__":
    update_sample(sys.argv[1] if len(sys.argv) > 1 else "../members/mig7lpqvfqpa36k5v3u8rc98/index.html")
