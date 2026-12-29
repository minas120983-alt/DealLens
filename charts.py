"""Plotly charts for the detail views. Readable on a phone; nothing pans or zooms."""
from __future__ import annotations

import re
from dataclasses import replace

import plotly.graph_objects as go

import engine

INK = "#e3fdfd"
MUTED = "#93a5c4"
GRID = "rgba(190,212,245,0.10)"
NIGHT = "#0b1126"
DCF_BLUE = "#3f8ce8"
MARKET_GREY = "#66738f"
FONT = "'DM Sans', 'DM Sans Ext', sans-serif"

CONFIG = {"displayModeBar": False, "responsive": True}


def _base(figure: go.Figure, height: int, **margins) -> go.Figure:
    figure.update_layout(
        height=height, margin={"l": 8, "r": 8, "t": 8, "b": 8, **margins},
        font={"family": FONT, "size": 14, "color": INK},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        hoverlabel={"bgcolor": "#eef7fb", "bordercolor": "#eef7fb", "font": {"color": "#060914", "size": 14}},
        dragmode=False, showlegend=False, bargap=0.35,
    )
    figure.update_xaxes(fixedrange=True, gridcolor=GRID, zeroline=False, automargin=True, tickfont={"color": MUTED})
    figure.update_yaxes(fixedrange=True, gridcolor=GRID, zeroline=False, automargin=True, tickfont={"color": MUTED})
    return figure


def reverse_curve(inputs: engine.Inputs, price: float, implied: float | None, money,
                  prefix: str = "") -> go.Figure:
    """Value per share at each growth rate, against today's price."""
    points = [inputs.growth] + ([implied] if implied is not None else [])
    start = max(min(points) - 0.06, -0.30)
    end = min(max(points) + 0.06, 0.60)
    xs = [start + (end - start) * n / 60 for n in range(61)]
    ys = [engine.value_per_share(replace(inputs, growth=x)) for x in xs]
    figure = go.Figure(go.Scatter(
        x=[x * 100 for x in xs], y=ys, mode="lines", line={"color": DCF_BLUE, "width": 2.5},
        customdata=[money(y) for y in ys],
        hovertemplate="Growth %{x:.1f}% a year<br>Value %{customdata} a share<extra></extra>"))
    figure.add_hline(y=price, line={"color": INK, "width": 1.5, "dash": "dash"},
                     annotation_text=f"Today {money(price)}", annotation_position="top left")
    marks = [("Price implies", implied, INK, "bottom right"),
             ("Your view", inputs.growth, DCF_BLUE, "top left")]
    for label, growth, colour, position in marks:
        if growth is None:
            continue
        value = engine.value_per_share(replace(inputs, growth=growth))
        figure.add_trace(go.Scatter(
            x=[growth * 100], y=[value], mode="markers+text", text=[f"{label} {growth:.1%}"],
            textposition=position, textfont={"color": INK, "size": 13},
            marker={"size": 11, "color": colour, "line": {"color": NIGHT, "width": 2}},
            cliponaxis=False, hoverinfo="skip"))
    _base(figure, height=320, t=24, l=44, b=56)
    figure.update_xaxes(title={"text": "Growth a year, years 1 to 5", "font": {"color": MUTED, "size": 13}},
                        ticksuffix="%", showgrid=False)
    figure.update_yaxes(rangemode="tozero", nticks=5, tickprefix=prefix)
    return figure


def cash_flows(history_labels: list[str], history: list[float], forecast: list[float], money_big,
               prefix: str = "") -> go.Figure:
    """Past cash flow in grey, forecast in blue, on one axis."""
    forecast_labels = [f"Yr {n}" for n in range(1, len(forecast) + 1)]
    figure = go.Figure()
    for labels, values, colour, kind in ((history_labels, history, MARKET_GREY, "Actual"),
                                         (forecast_labels, forecast, DCF_BLUE, "Forecast")):
        figure.add_trace(go.Bar(x=labels, y=values, name=kind, marker={"color": colour, "cornerradius": 4},
                                customdata=[money_big(v) for v in values],
                                hovertemplate=f"{kind} %{{x}}<br>%{{customdata}}<extra></extra>"))
    _base(figure, height=280, t=30, l=56, b=32)
    figure.update_layout(showlegend=True, legend={"orientation": "h", "x": 0, "y": 1.14})
    figure.update_xaxes(type="category", showgrid=False)
    figure.update_yaxes(nticks=5, tickprefix=prefix)
    return figure


# ---- extra tools -------------------------------------------------------------
TEAL = "#1fa588"
ORANGE = "#d9722e"


def scenario_bars(cases, price: float, money, prefix: str = "") -> go.Figure:
    names = [f"{c.name}, {c.weight:.0%}" for c in cases][::-1]
    values = [c.value for c in cases][::-1]
    figure = go.Figure(go.Bar(
        x=values, y=names, orientation="h", text=[money(v) for v in values], textposition="auto",
        insidetextfont={"color": "#ffffff", "size": 14}, outsidetextfont={"color": INK, "size": 14}, cliponaxis=False,
        marker={"color": DCF_BLUE, "cornerradius": 4},
        customdata=[f"Growth {c.growth:.1%} a year, cash margin {c.margin:.1%}" for c in cases][::-1],
        hovertemplate="%{y}<br>%{text} a share<br>%{customdata}<extra></extra>"))
    figure.add_vline(x=price, line={"color": INK, "width": 1.5, "dash": "dash"},
                     annotation_text=f"Today {money(price)}", annotation_position="top")
    _base(figure, height=230, t=34, r=64, b=32)
    figure.update_xaxes(range=[0, max(values + [price]) * 1.12], tickprefix=prefix, nticks=6)
    figure.update_yaxes(showgrid=False, ticksuffix="  ")
    return figure


def debt_paydown(path: list[float], money_big, prefix: str = "") -> go.Figure:
    labels = ["Start"] + [f"Yr {n}" for n in range(1, len(path))]
    figure = go.Figure(go.Bar(
        x=labels, y=path, text=[re.sub(r"(\d{3})\.\d", r"\1", money_big(v)) for v in path], textposition="outside", cliponaxis=False,
        textfont={"color": INK, "size": 12}, constraintext="none", textangle=0,
        marker={"color": DCF_BLUE, "cornerradius": 4},
        hovertemplate="%{x}<br>Debt, net of cash built up: %{text}<extra></extra>"))
    _base(figure, height=260, t=30, l=56, b=32)
    figure.update_layout(title={"text": "Debt owed at each year end", "font": {"size": 14, "color": MUTED}, "x": 0,
                                "y": .98})
    figure.update_xaxes(type="category", showgrid=False)
    figure.update_yaxes(nticks=4, tickprefix=prefix, zeroline=True, zerolinecolor=MUTED)
    return figure


def look_back(found, money_big, prefix: str = "") -> go.Figure:
    """Cash flow the old share price assumed, against what happened."""
    first = int(found.labels[0])
    assumed = [found.start_flow * (1 + found.implied) ** (int(label) - first) for label in found.labels]
    figure = go.Figure()
    for name, values, colour, dash in (("What the price assumed", assumed, INK, "dash"),
                                       ("What happened", found.flows, DCF_BLUE, "solid")):
        figure.add_trace(go.Scatter(
            x=found.labels, y=values, name=name, mode="lines+markers",
            line={"color": colour, "width": 2.5, "dash": dash}, marker={"size": 9, "color": colour},
            customdata=[money_big(v) for v in values],
            hovertemplate=f"{name}, %{{x}}<br>%{{customdata}}<extra></extra>"))
    _base(figure, height=290, t=34, l=56, b=32)
    figure.update_layout(showlegend=True, legend={"orientation": "h", "x": 0, "y": 1.16})
    figure.update_xaxes(type="category", showgrid=False)
    figure.update_yaxes(rangemode="tozero", nticks=5, tickprefix=prefix)
    return figure


def commodity_curve(inputs, average, elasticity, chosen, today, share_price, money, usd, name, low, high,
                    prefix: str = "") -> go.Figure:
    def value(x):
        margin = engine.margin_at_commodity_price(inputs.margin, x, average, elasticity)
        return max(engine.value_per_share(replace(inputs, margin=margin)), 0.0)

    xs = [low + (high - low) * n / 60 for n in range(61)]
    ys = [value(x) for x in xs]
    figure = go.Figure(go.Scatter(x=xs, y=ys, mode="lines", line={"color": DCF_BLUE, "width": 2.5},
                                  customdata=[money(y) for y in ys],
                                  hovertemplate=f"{name} $%{{x:,.2f}}<br>%{{customdata}} a share<extra></extra>"))
    figure.add_hline(y=share_price, line={"color": INK, "width": 1.5, "dash": "dash"},
                     annotation_text=f"Share price {money(share_price)}", annotation_position="bottom right")
    for label, x, colour, place in (("Today", today, INK, "bottom right"), ("Chosen", chosen, DCF_BLUE, "top left")):
        if low <= x <= high:
            figure.add_trace(go.Scatter(x=[x], y=[value(x)], mode="markers+text", text=[f"{label} {usd(x)}"],
                                        textposition=place, textfont={"color": INK, "size": 13}, cliponaxis=False,
                                        marker={"size": 11, "color": colour, "line": {"color": NIGHT, "width": 2}},
                                        hoverinfo="skip"))
    _base(figure, height=300, t=20, l=44, b=40)
    figure.update_xaxes(tickprefix="$", showgrid=False)
    figure.update_yaxes(rangemode="tozero", nticks=5, tickprefix=prefix)
    return figure


def growth_gap(items) -> go.Figure:
    """Dumbbells: growth in the price against past growth, one row per company."""
    items = [s for s in items if s.implied is not None][::-1]
    names = [s.name if len(s.name) < 19 else s.name[:17].rstrip() + "…" for s in items]
    if len(set(names)) < len(names):
        names = [s.ticker for s in items]
    figure = go.Figure()
    for name, s in zip(names, items):
        if s.past is not None:
            figure.add_trace(go.Scatter(x=[s.past * 100, s.implied * 100], y=[name, name], mode="lines",
                                        line={"color": MARKET_GREY, "width": 3}, hoverinfo="skip", showlegend=False))
    for label, values, colour in (("Past revenue growth", [s.past for s in items], TEAL),
                                  ("The price assumes", [s.implied for s in items], DCF_BLUE)):
        pairs = [(v * 100, n) for v, n in zip(values, names) if v is not None]
        figure.add_trace(go.Scatter(x=[p[0] for p in pairs], y=[p[1] for p in pairs], mode="markers", name=label,
                                    marker={"size": 15, "color": colour, "line": {"color": NIGHT, "width": 2}},
                                    hovertemplate=f"%{{y}}<br>{label}: %{{x:.1f}}% a year<extra></extra>"))
    _base(figure, height=110 + 48 * len(items), t=40, b=32)
    figure.update_layout(showlegend=True, legend={"orientation": "h", "x": 0, "y": 1.0, "yanchor": "bottom"})
    figure.update_xaxes(ticksuffix="%", nticks=5, tickangle=0, zeroline=True, zerolinecolor=MUTED)
    figure.update_yaxes(showgrid=False, categoryorder="array", categoryarray=names, range=[-0.6, len(items) - 0.4])
    return figure
