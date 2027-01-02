"""How the page looks and moves. Display only: every figure arrives already worked out and formatted."""
from __future__ import annotations

import html
import math
from pathlib import Path
from urllib.parse import quote

import streamlit as st

ASSETS = Path(__file__).resolve().parent / "assets"

def _image(svg: str, css_class: str = "") -> str:
    """Page HTML strips inline SVG, so drawings travel as images."""
    return f'<img class="{css_class}" alt="" src="data:image/svg+xml,{quote(svg)}">'


LOGO = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><circle cx="14" cy="14" r="9" fill="none" '
        'stroke="#e3fdfd" stroke-width="3.5"/><path d="M21 21l8 8" stroke="#9cc7dd" stroke-width="4.5" '
        'stroke-linecap="round"/></svg>')

_GLASS = ('<defs><linearGradient id="{id}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff" '
          'stop-opacity=".95"/><stop offset=".45" stop-color="#7fb6ec" stop-opacity=".55"/><stop offset="1" '
          'stop-color="#1d55a8" stop-opacity=".75"/></linearGradient></defs>')

CARDS = (
    ("Two ways to value it",
     "A discounted cash flow model and a comparison with similar companies, on one chart with today's price.",
     '<rect x="8" y="18" width="62" height="18" rx="9" fill="url(#g1)" stroke="#e3fdfd" stroke-opacity=".6"/>'
     '<rect x="22" y="44" width="56" height="18" rx="9" fill="url(#g1)" stroke="#e3fdfd" stroke-opacity=".6"/>'
     '<path d="M44 6v70" stroke="#e3fdfd" stroke-width="2"/>'),
    ("The bet inside the price",
     "DealLens runs the model backwards to find the growth you are paying for at today's share price.",
     '<circle cx="36" cy="36" r="26" fill="url(#g2)" stroke="#e3fdfd" stroke-width="3"/>'
     '<path d="M55 55l22 22" stroke="url(#g2)" stroke-width="11" stroke-linecap="round"/>'
     '<path d="M21 46l10-12 8 7 13-18" fill="none" stroke="#e3fdfd" stroke-width="3" stroke-linecap="round"/>'),
    ("What would prove you wrong",
     "For each assumption, see the level at which your view stops holding, and which one matters most.",
     '<path d="M43 8 76 68H10Z" fill="url(#g3)" stroke="#e3fdfd" stroke-width="2.5" stroke-linejoin="round"/>'
     '<path d="M43 30v18" stroke="#e3fdfd" stroke-width="6" stroke-linecap="round"/>'
     '<circle cx="43" cy="59" r="3.5" fill="#e3fdfd"/>'),
)


def _asset(name: str) -> str:
    return (ASSETS / name).read_text(encoding="utf-8")


def _part(name: str, data: dict, key: str) -> None:
    component = st.components.v2.component(f"deallens_{name}", css=_asset("parts.css"),
                                           js=_asset("core.js") + "\n" + _asset(f"{name}.js"))
    component(data=data, key=key)


def page_style() -> None:
    st.html(f"<style>{_asset('page.css')}</style>")
    if st.get_option("theme.base") != "dark":
        st.error("The design settings are missing. Upload the hidden .streamlit folder, with its config.toml, "
                 "next to app.py.")


def brand() -> None:
    watch = st.query_params.get("w", "")      # keep the watchlist when going home
    home = "./?w=" + quote(watch, safe=",") if watch else "./"
    st.html(f'<a class="brand" href="{home}" target="_self">{_image(LOGO)}DealLens</a>')


def page_title(title: str, note: str) -> None:
    st.html(f'<div class="page-title"><h1>{html.escape(title)}</h1><p>{html.escape(note)}</p></div>')


def share(ident: str, query: str) -> None:
    _part("share", {"id": ident, "query": query}, "share")


def nav_links(items: list[tuple[str, str]]) -> None:
    links = "".join(f'<a href="#{anchor}">{html.escape(label)}</a>' for anchor, label in items)
    st.html(f'<nav class="links">{links}</nav>')


def anchor(name: str) -> None:
    st.html(f'<span class="anchor" id="{name}"></span>')


def section(anchor_id: str, title: str, note: str = "") -> None:
    body = f"<p>{html.escape(note)}</p>" if note else ""
    st.html(f'<div class="section-head" id="{anchor_id}"><h2>{html.escape(title)}</h2>{body}</div>')


def panel_title(text: str) -> None:
    st.html(f'<p class="panel-title">{html.escape(text)}</p>')


def hero_headline(text: str) -> None:
    words = " ".join(f'<span style="animation-delay:{0.08 * i:.2f}s">{html.escape(word)}</span>'
                     for i, word in enumerate(text.split()))
    st.html(f'<h1 class="headline">{words}</h1>')


def lede(text: str) -> None:
    st.html(f'<p class="lede">{html.escape(text)}</p>')


def cards() -> None:
    cells = "".join(
        '<div class="card">' + _image(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 86 86">'
                                    f'{_GLASS.format(id=f"g{n}")}{art}</svg>') +
        f'<h3>{html.escape(title)}</h3><p>{html.escape(text)}</p></div>'
        for n, (title, text, art) in enumerate(CARDS, start=1))
    st.html(f'<div class="cards">{cells}</div>')


def company_header(name: str, meta: str, price: str, invented: bool) -> None:
    note = '<span class="invented">Every number here is invented</span>' if invented else ""
    st.html(f'<div class="company"><div><h1>{html.escape(name)}</h1><div class="meta">{html.escape(meta)}{note}</div>'
            f'</div><div class="price">{html.escape(price)}</div></div>')


def one_step_back() -> None:
    """Makes the browser's Back button work on Streamlit's hosting."""
    with st.container(key="backfix"):
        _part("back", {}, "back")


def footer() -> None:
    st.html('<div class="footer"><div class="big">What is the share price<br>betting on?</div>'
            '<div class="small">For education only. This is not investment advice. Data can be delayed or wrong.'
            '</div></div>')


# ---- animated parts -------------------------------------------------------
def lens() -> None:
    _part("lens", {}, "lens")


def headline(ident: str, sentence: str, stats: list[tuple[str, str, str]], key: str = "headline",
             small: bool = False) -> None:
    """`sentence` is HTML made of fixed wording and escaped figures."""
    _part("headline", {"id": ident, "sentence": sentence, "small": small,
                       "stats": [{"label": a, "value": b, "note": c} for a, b, c in stats]}, key)


def axis(low: float, high: float, count: int = 6) -> list[float]:
    """Round numbers inside [low, high] for an axis."""
    span = high - low
    if span <= 0:
        return [low]
    rough = span / count
    size = 10 ** math.floor(math.log10(rough))
    step = next(m * size for m in (1, 2, 2.5, 5, 10) if m * size >= rough)
    first = math.ceil(low / step)
    return [round(n * step, 10) for n in range(first, int(math.floor(high / step)) + 1)]


def football_field(ident: str, bars: list[dict], price: float, money) -> None:
    lows = [b["low"] for b in bars] + [price]
    highs = [b["high"] for b in bars] + [price]
    span = (max(highs) - min(lows)) or price or 1
    start, end = max(min(lows) - 0.06 * span, 0), max(highs) + 0.06 * span

    _part("field", {
        "id": ident, "from": start, "to": end, "price": price, "price_text": money(price),
        "ticks": [{"value": v, "text": short_money(money(v))} for v in axis(start, end)],
        "bars": [{**b, "low_text": money(b["low"]), "high_text": money(b["high"])} for b in bars],
    }, "football")


def readout(ident: str, value: str, gap: str, tone: str) -> None:
    _part("readout", {"id": ident, "value": value, "gap": gap, "tone": tone}, "readout")


def proof(ident: str, lead: str, heading: str, rows: list[tuple[str, str, str, str]]) -> None:
    _part("proof", {"id": ident, "lead": lead, "heading": heading,
                    "rows": [{"name": a, "yours": b, "limit": c, "reference": d} for a, b, c, d in rows]}, "proof")


def short_money(text: str) -> str:
    return text[:-3] if text.endswith(".00") else text


def futures(ident: str, data: dict) -> None:
    _part("futures", {"id": ident, **data}, "futures")


def study(ident: str, data: dict) -> None:
    _part("study", {"id": ident, **data}, "study")


def drivers(ident: str, data: dict) -> None:
    _part("drivers", {"id": ident, **data}, "drivers")
