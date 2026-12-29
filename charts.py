"""Plotly charts for the detail views. Readable on a phone; nothing pans or zooms."""
from __future__ import annotations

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
