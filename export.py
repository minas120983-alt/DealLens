"""The downloads: an Excel model with live formulas, and a one-page PDF."""
from __future__ import annotations

import datetime
import io
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import data
import engine
import insight
from formats import pct, symbol

FONT = Path(__file__).resolve().parent / "static" / "dm-sans-latin-wght-normal.woff2"
MILLION = 1e6


def file_stem(v: SimpleNamespace) -> str:
    return "DealLens " + "".join(ch if ch.isalnum() else "-" for ch in v.company.ticker)


# --------------------------------------------------------------------------
# Excel
# --------------------------------------------------------------------------
class _Sheet:
    """Writes each formula together with its value, so previews that can't calculate still show figures."""

    def __init__(self, book, formats, name, widths):
        self.sheet, self.f, self.name = book.add_worksheet(name), formats, name
        self.sheet.hide_gridlines(2)
        for column, width in enumerate(widths):
            self.sheet.set_column(column, column, width)
        self.sheet.set_landscape()
        self.sheet.fit_to_pages(1, 0)

    def text(self, cell, value, style="text"):
        self.sheet.write_string(cell, str(value), self.f[style])

    def put(self, cell, value, style):
        if value is None:
            self.sheet.write_string(cell, "n/a", self.f["muted"])
        else:
            self.sheet.write_number(cell, value, self.f[style])

    def calc(self, cell, formula, value, style):
        self.sheet.write_formula(cell, "=" + formula, self.f[style], value)


def _formats(book, prefix: str) -> dict:
    money = f'"{prefix}"#,##0.00;[Red]-"{prefix}"#,##0.00'
    kinds = {"num": "#,##0.0;[Red]-#,##0.0", "pct": "0.0%;[Red]-0.0%", "x": '0.0"x"', "money": money,
             "factor": "0.000", "beta": "0.00", "year": "0"}
    base = {"font_name": "Arial", "font_size": 10}
    out = {"text": book.add_format(base),
           "wrap": book.add_format({**base, "text_wrap": True, "valign": "top"}),
           "muted": book.add_format({**base, "font_color": "#5B677D", "italic": True}),
           "note": book.add_format({**base, "font_color": "#5B677D", "italic": True, "indent": 1}),
           "title": book.add_format({**base, "font_size": 16, "bold": True, "font_color": "#10254F"}),
           "head": book.add_format({**base, "bold": True, "font_color": "#FFFFFF", "bg_color": "#10254F"}),
           "headr": book.add_format({**base, "bold": True, "font_color": "#FFFFFF", "bg_color": "#10254F",
                                     "align": "right"}),
           "bold": book.add_format({**base, "bold": True, "top": 1})}
    for name, number in kinds.items():
        out[name] = book.add_format({**base, "num_format": number})
        out["in_" + name] = book.add_format({**base, "num_format": number, "font_color": "#0000FF",
                                             "bg_color": "#FFF9E5"})
        out["link_" + name] = book.add_format({**base, "num_format": number, "font_color": "#007A33"})
        out["sum_" + name] = book.add_format({**base, "num_format": number, "bold": True, "top": 1})
    return out


def _col(n: int) -> str:
    return chr(ord("A") + n)


def excel_model(v: SimpleNamespace) -> bytes:
    import xlsxwriter

    buffer = io.BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True, "use_future_functions": True})
    f = _formats(book, symbol(v.company.currency))
    summary = _Sheet(book, f, "Summary", [58, 18, 18, 18, 40])
    if v.inputs is not None and v.result is not None:
        _inputs_sheet(book, f, v)
        _dcf_sheet(book, f, v)
        _sensitivity_sheet(book, f, v)
        _scenario_sheet(book, f, v)
    if v.bank is not None:
        _bank_sheet(book, f, v)
    if v.peers:
        _peers_sheet(book, f, v)
    if v.deal is not None:
        _lbo_sheet(book, f, v)
    _summary(summary, v)
    book.set_calc_mode("auto")
    book.close()
    return buffer.getvalue()


def _summary(s: _Sheet, v) -> None:
    c = v.company
    s.text("A1", c.name, "title")
    s.text("A2", f"{c.ticker}, {c.currency}. Made with DealLens on {datetime.date.today():%d %B %Y}.", "muted")
    s.text("A4", "Result", "head"); s.text("B4", "", "head")
    row = 5
    if v.result is not None:
        for label, formula, value, style in (
                ("Share price today", "Inputs!B5", c.price, "link_money"),
                ("Cash flow value per share", "DCF!B24", v.result.value_per_share, "link_money"),
                ("Value against price", "B6/B5-1", v.result.value_per_share / c.price - 1, "pct"),
                ("Enterprise value (millions)", "DCF!B19", v.result.enterprise_value / MILLION, "link_num"),
                ("Share of value after year five", "DCF!B25", v.result.share_after_first_years, "link_pct")):
            s.text(f"A{row}", label); s.calc(f"B{row}", formula, value, style)
            row += 1
        s.text(f"A{row}", "Growth the price implies (solved in the app, not live)")
        s.put(f"B{row}", v.implied, "pct")
        row += 1
    elif v.bank is not None:
        for label, formula, value, style in (
                ("Share price today", "Bank!B5", c.price, "link_money"),
                ("Value per share", "Bank!B15", v.bank.value, "link_money"),
                ("Return on equity the price implies", "Bank!B16", v.bank.implied_roe, "link_pct")):
            s.text(f"A{row}", label); s.calc(f"B{row}", formula, value, style)
            row += 1
    row += 1
    s.text(f"A{row}", "How to read this file", "head"); s.text(f"B{row}", "", "head")
    for line in ("Blue on cream: inputs. Change them and everything recalculates.",
                 "Black: formulas. Green: links to another sheet.",
                 "Money is in millions, except per-share figures.",
                 "Source: invented figures." if c.is_demo else "Source: Yahoo Finance, through DealLens. Check big calls against the annual report.",
                 "For education only. Not investment advice."):
        row += 1
        s.text(f"A{row}", line)
    s.sheet.set_first_sheet()
    s.sheet.activate()


def _inputs_sheet(book, f, v) -> None:
    s, c, i = _Sheet(book, f, "Inputs", [44, 16, 60]), v.company, v.inputs
    s.text("A1", "Inputs", "title")
    s.text("A2", f"Money in {c.currency} millions, except the share price", "muted")
    for cell, head in (("A4", "Company"), ("B4", "Value"), ("C4", "Where it comes from")):
        s.text(cell, head, "headr" if cell == "B4" else "head")
    source = "Invented" if c.is_demo else "Yahoo Finance, or typed in the app"
    rows = [("Share price", c.price, "in_money", source),
            ("Revenue, last 12 months", i.revenue / MILLION, "in_num", source),
            ("Debt, without leases", data.debt_without_leases(c) / MILLION, "in_num", source),
            ("Cash and short-term investments", c.cash / MILLION, "in_num", source),
            ("Minority interests and preferred shares", c.other_claims / MILLION, "in_num", source),
            ("Shares in issue (millions)", c.shares / MILLION, "in_num", source),
            ("Growth a year, years 1 to 5", i.growth, "in_pct", "Your slider"),
            ("Cash margin (free cash flow / revenue)", i.margin, "in_pct", "Your slider"),
            ("Discount rate (WACC)", i.wacc, "in_pct", f"Your slider. Market data suggests {pct(v.wacc.wacc)}"),
            ("Long-run growth", i.terminal_growth, "in_pct", "Your slider"),
            ("Years of fading growth after year 5 (0 to 5)", i.fade_years, "in_year", "More options in the app")]
    for n, (label, value, style, note) in enumerate(rows, start=5):
        s.text(f"A{n}", label); s.put(f"B{n}", value, style); s.text(f"C{n}", note, "note")
    s.sheet.data_validation("B15", {"validate": "integer", "criteria": "between", "minimum": 0, "maximum": 5})
    s.text("A18", "Discount rate, worked out from market data (for reference)", "head"); s.text("B18", "", "head")
    w = v.wacc
    build = [("Government bond yield", w.risk_free, "in_pct"), ("Equity risk premium", w.erp, "in_pct"),
             ("Beta used", w.beta, "in_beta"), ("Cost of debt before tax", w.cost_of_debt, "in_pct"),
             ("Tax rate", w.tax_rate, "in_pct")]
    for n, (label, value, style) in enumerate(build, start=19):
        s.text(f"A{n}", label); s.put(f"B{n}", value, style)
    s.text("A24", "Cost of equity"); s.calc("B24", "B19+B21*B20", w.cost_of_equity, "pct")
    s.text("A25", "Weight of equity"); s.calc("B25", "B5*B10/(B5*B10+B7)", w.equity_weight, "pct")
    s.text("A26", "Weighted average cost of capital", "bold")
    s.calc("B26", "B25*B24+(1-B25)*B22*(1-B23)", w.wacc, "sum_pct")


def _dcf_sheet(book, f, v) -> None:
    s, i, r = _Sheet(book, f, "DCF", [44] + [12] * 10), v.inputs, v.result
    s.text("A1", "Discounted cash flow", "title")
    s.text("A2", "Millions. Cash arrives at each year end.", "muted")
    s.text("A4", "Year", "head")
    n_years, revenue, factor_total = 5 + i.fade_years, i.revenue / MILLION, 0.0
    for n in range(1, 11):
        c, before = _col(n), _col(n - 1)
        on = n <= n_years
        s.sheet.write_number(f"{c}4", n, f["headr"])
        s.calc(f"{c}5", f"IF({c}4<=5+Inputs!$B$15,1,0)", int(on), "year")
        growth = r.growth_path[n - 1] if on else 0.0
        s.calc(f"{c}6", f"IF({c}5=0,0,IF({c}4<=5,Inputs!$B$11,Inputs!$B$11+(Inputs!$B$14-Inputs!$B$11)"
               f"*({c}4-5)/MAX(Inputs!$B$15,1)))", growth, "pct")
        previous = "Inputs!$B$6" if n == 1 else f"{before}7"
        revenue *= 1 + growth
        s.calc(f"{c}7", f"{previous}*(1+{c}6)", revenue, "num")
        flow = r.cash_flows[n - 1] / MILLION if on else 0.0
        s.calc(f"{c}8", f"{c}7*Inputs!$B$12*{c}5", flow, "num")
        factor = 1 / (1 + i.wacc) ** n
        s.calc(f"{c}9", f"1/(1+Inputs!$B$13)^{c}4", factor, "factor")
        s.calc(f"{c}10", f"{c}8*{c}9", flow * factor, "num")
    for row, label in ((5, "In the forecast? (1 = yes)"), (6, "Growth"), (7, "Revenue"), (8, "Free cash flow"),
                       (9, "Discount factor"), (10, "Worth today")):
        s.text(f"A{row}", label)
    s.text("A12", "From cash flows to a share price", "head"); s.text("B12", "", "head")
    last = r.cash_flows[-1] / MILLION
    rows = [
        (13, "Present value of years 1 to 5", "SUM(B10:F10)", r.pv_first_years / MILLION, "num"),
        (14, "Present value of the fading years", "SUM(G10:K10)", r.pv_fade_years / MILLION, "num"),
        (15, "Final year's cash flow", "INDEX(B8:K8,5+Inputs!B15)", last, "num"),
        (16, "Value of everything after, at that date", "B15*(1+Inputs!B14)/(Inputs!B13-Inputs!B14)",
         r.terminal_value / MILLION, "num"),
        (17, "Discount factor for that date", "INDEX(B9:K9,5+Inputs!B15)", 1 / (1 + i.wacc) ** n_years, "factor"),
        (18, "Present value of everything after", "B16*B17", r.pv_terminal / MILLION, "num"),
        (19, "Enterprise value", "B13+B14+B18", r.enterprise_value / MILLION, "sum_num"),
        (20, "Less debt, net of cash", "-(Inputs!B7-Inputs!B8)", -i.net_debt / MILLION, "num"),
        (21, "Less minority interests and preferred shares", "-Inputs!B9", -i.other_claims / MILLION, "num"),
        (22, "Value to shareholders", "SUM(B19:B21)", r.equity_value / MILLION, "sum_num"),
        (23, "Shares (millions)", "Inputs!B10", i.shares / MILLION, "link_num"),
        (24, "Value per share", "B22/B23", r.value_per_share, "sum_money"),
        (25, "Share of value after year five", "(B14+B18)/B19", r.share_after_first_years, "pct")]
    for row, label, formula, value, style in rows:
        s.text(f"A{row}", label, "bold" if style.startswith("sum") else "text")
        s.calc(f"B{row}", formula, value, style)
    s.sheet.freeze_panes(4, 1)


def _sensitivity_sheet(book, f, v) -> None:
    from dataclasses import replace
    s, i = _Sheet(book, f, "Sensitivity", [44] + [12] * 11), v.inputs
    s.text("A1", "Value per share: discount rate against long-run growth", "title")
    s.text("A2", "Live formulas. The middle cell equals the DCF sheet.", "muted")
    s.text("A4", "Discount rate down, long-run growth across", "head")
    steps = (-0.01, -0.005, 0.0, 0.005, 0.01)
    terminals = [i.terminal_growth + d for d in steps]
    waccs = [i.wacc + d for d in (-0.02, -0.01, 0.0, 0.01, 0.02)]
    for n, (d, t) in enumerate(zip(steps, terminals), start=1):
        s.calc(f"{_col(n)}4", f"Inputs!$B$14+({d})", t, "pct")
    # Cash flows depend on long-run growth through the fading years, so each column gets its own row.
    s.text("A12", "Cash flow at each long-run growth rate", "head")
    for n in range(1, 11):
        s.sheet.write_number(f"{_col(n)}12", n, f["headr"])
    base = i.revenue * i.margin / MILLION
    flows = []
    for k, t in enumerate(terminals):
        row = 13 + k
        s.calc(f"A{row}", f"{_col(k + 1)}4", t, "pct")
        path = engine.growth_path(i.growth, t, i.years, i.fade_years)
        flow, line = base, []
        for n in range(1, 11):
            c = _col(n)
            g = path[n - 1] if n <= len(path) else 0.0
            flow *= 1 + g
            line.append(flow if n <= len(path) else 0.0)
            previous = "Inputs!$B$6*Inputs!$B$12" if n == 1 else f"{_col(n - 1)}{row}"
            s.calc(f"{c}{row}", f"IF({c}$12>5+Inputs!$B$15,0,{previous}*(1+IF({c}$12<=5,Inputs!$B$11,Inputs!$B$11"
                   f"+($A{row}-Inputs!$B$11)*({c}$12-5)/MAX(Inputs!$B$15,1))))", line[-1], "num")
        flows.append(line)
    for r_, (d, w) in enumerate(zip((-0.02, -0.01, 0.0, 0.01, 0.02), waccs), start=5):
        s.calc(f"A{r_}", f"Inputs!$B$13+({d})", w, "pct")
        for k, t in enumerate(terminals):
            c, row = _col(k + 1), 13 + k
            ok = w > t
            value = engine.value_per_share(replace(i, wacc=w, terminal_growth=t)) if ok else None
            formula = (f'IF($A{r_}<={c}$4,"n/a",(SUMPRODUCT($B${row}:$K${row}/(1+$A{r_})^$B$12:$K$12)'
                       f"+INDEX($B${row}:$K${row},5+Inputs!$B$15)*(1+{c}$4)/($A{r_}-{c}$4)/(1+$A{r_})^(5+Inputs!$B$15)"
                       f"-(Inputs!$B$7-Inputs!$B$8)-Inputs!$B$9)/Inputs!$B$10)")
            s.calc(f"{c}{r_}", formula, "n/a" if value is None else value, "sum_money" if d == 0 and k == 2 else "money")


def _scenario_sheet(book, f, v) -> None:
    s, i = _Sheet(book, f, "Scenarios", [44, 14, 14, 14]), v.inputs
    s.text("A1", "Bear, base and bull", "title")
    s.text("A2", "Same discount rate throughout. Weights should add to 100%.", "muted")
    s.text("A4", "", "head")
    # Value per share = (revenue x margin x multiple - claims) / shares, where the multiple sums the growth path.
    labels = ("Growth a year, years 1 to 5", "Cash margin", "How likely", "Present value of 1 of today's cash flow",
              "Value per share (never below zero)")
    for n, label in enumerate(labels, start=5):
        s.text(f"A{n}", label, "bold" if n == 9 else "text")
    s.text("A13", "Growth and present value factors by year", "head")
    for k in range(3):
        s.text(f"{_col(k + 1)}13", "", "head")
    from dataclasses import replace
    for k, case in enumerate(v.cases):
        c = _col(k + 1)
        s.text(f"{c}4", case.name, "headr")
        if case.name == "Base":
            s.calc(f"{c}5", "Inputs!B11", case.growth, "link_pct"); s.calc(f"{c}6", "Inputs!B12", case.margin, "link_pct")
            s.calc(f"{c}7", "1-B7-D7", case.weight, "pct")
        else:
            s.put(f"{c}5", case.growth, "in_pct"); s.put(f"{c}6", case.margin, "in_pct"); s.put(f"{c}7", case.weight, "in_pct")
        path = engine.growth_path(case.growth, i.terminal_growth, i.years, i.fade_years)
        level = 1.0
        for n in range(1, 11):
            row = 13 + n
            if k == 0:
                s.sheet.write_number(f"A{row}", n, f["year"])
            on = n <= len(path)
            level *= 1 + (path[n - 1] if on else 0.0)
            before = "1" if n == 1 else f"{c}{row - 1}"
            s.calc(f"{c}{row}", f"IF($A{row}>5+Inputs!$B$15,0,{before}*(1+IF($A{row}<=5,{c}$5,{c}$5+(Inputs!$B$14-{c}$5)"
                   f"*($A{row}-5)/MAX(Inputs!$B$15,1))))", level if on else 0.0, "factor")
        unit = engine.dcf(replace(i, growth=case.growth, margin=1.0)).enterprise_value / i.revenue
        s.calc(f"{c}8", f"SUMPRODUCT({c}14:{c}23/(1+Inputs!$B$13)^$A$14:$A$23)+INDEX({c}14:{c}23,5+Inputs!$B$15)"
               "*(1+Inputs!$B$14)/(Inputs!$B$13-Inputs!$B$14)/(1+Inputs!$B$13)^(5+Inputs!$B$15)", unit, "factor")
        s.calc(f"{c}9", f"MAX(0,(Inputs!$B$6*{c}6*{c}8-(Inputs!$B$7-Inputs!$B$8)-Inputs!$B$9)/Inputs!$B$10)",
               case.value, "sum_money")
    weighted = engine.weighted_value([c.value for c in v.cases], [c.weight for c in v.cases])
    s.text("A11", "Weighted value per share", "bold")
    s.calc("B11", "SUMPRODUCT(B7:D7,B9:D9)", weighted, "sum_money")


def _peers_sheet(book, f, v) -> None:
    c, a = v.company, v.analysis
    s = _Sheet(book, f, "Peers", [38, 16, 16, 16, 16, 14, 14, 12, 12])
    s.text("A1", "Comparable companies", "title")
    s.text("A2", f"{c.currency} millions. Put 0 in a Use column to leave a company out.", "muted")
    for n, head in enumerate(("Company", "Market value", "Enterprise value", "EBITDA", "Net profit", "EV/EBITDA", "P/E",
                              "Use EV", "Use P/E")):
        s.text(f"{_col(n)}4", head, "headr" if n else "head")
    use_ev = engine.drop_outliers(a["ev_ebitda"], engine.EV_EBITDA_CAP)
    use_pe = engine.drop_outliers(a["pe"], engine.PE_CAP)
    if data.is_lender(c):
        use_ev = [False] * len(use_ev)
    row = 5
    for peer, ev, pe, ke, kp in zip(v.peers, a["ev_ebitda"], a["pe"], use_ev, use_pe):
        s.text(f"A{row}", peer.name)
        for column, value in (("B", peer.market_cap), ("C", peer.enterprise_value), ("D", peer.ebitda),
                              ("E", peer.net_income)):
            s.put(f"{column}{row}", None if value is None else value / MILLION, "in_num")
        s.calc(f"F{row}", f'IFERROR(IF(AND(C{row}>0,D{row}>0),C{row}/D{row},"n/a"),"n/a")', "n/a" if ev is None else ev, "x")
        s.calc(f"G{row}", f'IFERROR(IF(AND(B{row}>0,E{row}>0),B{row}/E{row},"n/a"),"n/a")', "n/a" if pe is None else pe, "x")
        s.put(f"H{row}", int(ke), "in_year"); s.put(f"I{row}", int(kp), "in_year")
        row += 1
    first, last = 5, row - 1
    row += 1
    for n, head in enumerate(("Result", "Lower quarter", "Median", "Upper quarter", "Price at median")):
        s.text(f"{_col(n)}{row}", head, "headr" if n else "head")
    net = None if None in (c.debt, c.cash) else c.debt - c.cash
    row += 1
    figures = row + 4
    for label, column, use, stats, implied in (("EV/EBITDA", "F", "H", a["stats_ev"], a["implied_ev"]),
                                               ("P/E", "G", "I", a["stats_pe"], a["implied_pe"])):
        if not stats:
            continue
        s.text(f"A{row}", label)
        for cell, q, value in (("B", 0.25, stats.p25), ("C", 0.5, stats.median), ("D", 0.75, stats.p75)):
            # AGGREGATE skips companies marked 0 and text, and matches the app's percentile.
            s.calc(f"{cell}{row}", f"AGGREGATE(16,6,{column}{first}:{column}{last}/({use}{first}:{use}{last}=1),{q})",
                   value, "x")
        if implied:
            formula = (f"(C{row}*B{figures}-B{figures + 2}-B{figures + 3})/B{figures + 4}" if label == "EV/EBITDA"
                       else f"C{row}*B{figures + 1}/B{figures + 4}")
            s.calc(f"E{row}", formula, implied[1], "sum_money")
        row += 1
    s.text(f"A{figures - 1}", f"{c.name}", "head"); s.text(f"B{figures - 1}", "", "head")
    for n, (label, value) in enumerate((("EBITDA", c.ebitda), ("Net profit", c.net_income), ("Debt, net of cash", net),
                                        ("Minority interests and preferred shares", c.other_claims),
                                        ("Shares (millions)", c.shares))):
        s.text(f"A{figures + n}", label); s.put(f"B{figures + n}", None if value is None else value / MILLION, "in_num")


def _lbo_sheet(book, f, v) -> None:
    d = v.deal
    r = engine.lbo(d)
    s = _Sheet(book, f, "LBO", [44, 14, 14, 14, 14, 14, 14])
    s.text("A1", "Leveraged buyout", "title")
    s.text("A2", "Millions. Existing debt refinanced, all spare cash repays debt, interest on opening balances.", "muted")
    s.text("A4", "Assumptions", "head"); s.text("B4", "", "head")
    rows = [("Premium over today's price", d.premium, "in_pct"), ("Debt / EBITDA", d.debt_multiple, "in_x"),
            ("Sale multiple in year 5 (EV/EBITDA)", d.exit_multiple, "in_x"), ("Interest rate", d.interest_rate, "in_pct"),
            ("Fees, share of purchase value", d.fees, "in_pct"), ("Tax rate", d.tax_rate, "in_pct"),
            ("EBITDA, last 12 months", d.ebitda / MILLION, "in_num"), ("Return the buyer wants", 0.20, "in_pct")]
    for n, (label, value, style) in enumerate(rows, start=5):
        s.text(f"A{n}", label); s.put(f"B{n}", value, style)
    s.text("A14", "Paying for it", "head"); s.text("B14", "", "head")
    deal = [(15, "Purchase value of the business",
             "Inputs!B5*(1+B5)*Inputs!B10+Inputs!B7-Inputs!B8+Inputs!B9", r.entry_value / MILLION, "num"),
            (16, "Fees", "B15*B9", r.fees / MILLION, "num"),
            (17, "New debt", "B6*B11", r.debt / MILLION, "num"),
            (18, "Investors' money", "B15+B16-B17", r.equity_in / MILLION, "sum_num")]
    for row, label, formula, value, style in deal:
        s.text(f"A{row}", label, "bold" if style.startswith("sum") else "text"); s.calc(f"B{row}", formula, value, style)
    s.text("A20", "Year", "head")
    s.sheet.write_number("B20", 0, f["headr"])
    s.text("A21", "EBITDA"); s.calc("B21", "B11", d.ebitda / MILLION, "num")
    for row, label in ((22, "Free cash flow before interest"), (23, "Interest"), (24, "Interest after tax relief"),
                       (25, "Debt at year end, net of cash built up")):
        s.text(f"A{row}", label)
    s.calc("B25", "B17", r.debt / MILLION, "num")
    for n in range(1, 6):
        c, p = _col(n + 1), _col(n)
        s.sheet.write_number(f"{c}20", n, f["headr"])
        s.calc(f"{c}21", f"{p}21*(1+Inputs!$B$11)", d.ebitda * (1 + d.growth) ** n / MILLION, "num")
        s.calc(f"{c}22", f"DCF!{_col(n)}8", d.cash_flows[n - 1] / MILLION, "link_num")
        s.calc(f"{c}23", f"MAX({p}25,0)*$B$8", r.interest[n - 1] / MILLION, "num")
        s.calc(f"{c}24", f"{c}23*(1-$B$10)", r.interest[n - 1] * (1 - d.tax_rate) / MILLION, "num")
        s.calc(f"{c}25", f"{p}25+{c}24-{c}22", r.net_debt_path[n] / MILLION, "num")
    s.text("A27", "Selling it", "head"); s.text("B27", "", "head")
    ceiling = engine.lbo_price_for_return(d, 0.20)
    out = [(28, "Sale value", "B7*G21", r.exit_value / MILLION, "num"),
           (29, "Investors receive", "B28-G25", r.equity_out / MILLION, "num"),
           (30, "Money back per 1 invested", 'IF(B18>0,MAX(B29,0)/B18,"n/a")', r.multiple_of_money, "x"),
           (31, "Return a year (IRR)", 'IF(B18>0,IF(B30>0,B30^(1/5)-1,-1),"n/a")', r.irr, "sum_pct"),
           (32, "Most to pay per share for the return wanted",
            'IF(B29>0,((B29/(1+B12)^5+B17)/(1+B9)-(Inputs!B7-Inputs!B8)-Inputs!B9)/Inputs!B10,"n/a")',
            ceiling, "sum_money")]
    for row, label, formula, value, style in out:
        if row == 32 and value is None and r.equity_out > 0:    # a negative price: the sheet shows it, the app hides it
            value = ((r.equity_out / 1.2 ** 5 + r.debt) / (1 + d.fees) - d.net_debt - d.other_claims) / d.shares
        s.text(f"A{row}", label, "bold" if style.startswith("sum") else "text")
        s.calc(f"B{row}", formula, "n/a" if value is None else value, style)


def _bank_sheet(book, f, v) -> None:
    s, c, b = _Sheet(book, f, "Bank", [48, 16, 50]), v.company, v.bank
    s.text("A1", "Return on equity against price to book", "title")
    s.text("A2", "Millions, except per-share figures", "muted")
    s.text("A4", "Inputs", "head"); s.text("B4", "", "head")
    rows = [("Share price", c.price, "in_money"), ("Shareholders' equity (book value)", c.book_equity / MILLION, "in_num"),
            ("Shares in issue (millions)", c.shares / MILLION, "in_num"), ("Return on equity", b.roe, "in_pct"),
            ("Cost of equity", b.cost_of_equity, "in_pct"), ("Long-run growth", b.growth, "in_pct")]
    for n, (label, value, style) in enumerate(rows, start=5):
        s.text(f"A{n}", label); s.put(f"B{n}", value, style)
    s.text("A12", "Result", "head"); s.text("B12", "", "head")
    ratio = engine.justified_price_to_book(b.roe, b.cost_of_equity, b.growth)
    for row, label, formula, value, style in (
            (13, "Book value per share", "B6/B7", b.book_per_share, "money"),
            (14, "Price to book it deserves: (ROE - growth) / (cost of equity - growth)", "(B8-B10)/(B9-B10)", ratio, "x"),
            (15, "Value per share", "MAX(0,B13*B14)", b.value, "sum_money"),
            (16, "Return on equity the price implies", "B5/B13*(B9-B10)+B10", b.implied_roe, "sum_pct")):
        s.text(f"A{row}", label); s.calc(f"B{row}", formula, value, style)


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------
_fonts_ready = False


def _fonts() -> None:
    global _fonts_ready
    if _fonts_ready:
        return
    from fontTools import ttLib
    from fontTools.varLib import instancer
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    # PDFs need fixed weights, so cut two from the variable font the page uses.
    for name, weight in (("DL", 400), ("DLB", 600)):
        font = instancer.instantiateVariableFont(ttLib.TTFont(FONT), {"wght": weight})
        font.flavor = None
        for record in font["name"].names:
            if record.nameID in (3, 4, 6):
                record.string = f"DMSans-{weight}"
        out = io.BytesIO()
        font.save(out)
        out.seek(0)
        pdfmetrics.registerFont(TTFont(name, out))
    _fonts_ready = True


def plain(text: str) -> str:
    """Only characters the PDF font can draw."""
    from reportlab.pdfbase import pdfmetrics
    _fonts()
    known = pdfmetrics.getFont("DL").face.charToGlyph
    text = str(text).replace("₹", "INR ").replace("₪", "ILS ")
    out = []
    for ch in text:
        if ord(ch) in known:
            out.append(ch)
        else:
            out.append("".join(c for c in unicodedata.normalize("NFKD", ch) if ord(c) in known) or "?")
    return "".join(out)


def pdf_page(v: SimpleNamespace, verdict: str, stats: list[tuple[str, str, str]], proof: list[tuple[str, str, str]],
             assumptions: list[tuple[str, str]]) -> bytes:
    """One A4 page. `verdict` is plain text."""
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen.canvas import Canvas

    _fonts()
    navy, ink, grey, line = (HexColor(x) for x in ("#10254F", "#1B2436", "#5B677D", "#D5DBE6"))
    colours = {"dcf": HexColor("#2F74C9"), "peers": HexColor("#16866E"), "deal": HexColor("#C4611F"),
               "market": HexColor("#8C97AB")}
    c, money = v.company, v.money
    buffer = io.BytesIO()
    page = Canvas(buffer, pagesize=A4)
    page.setTitle(plain(f"{c.name}: DealLens one-page valuation"))
    width, height = A4
    left, right = 46, width - 46

    def text(x, y, value, size=10, font="DL", colour=ink, align="left"):
        page.setFont(font, size); page.setFillColor(colour)
        value = plain(value)
        getattr(page, {"left": "drawString", "right": "drawRightString", "centre": "drawCentredString"}[align])(x, y, value)

    def fitted(value, size, space, font="DL"):
        value = plain(value)
        if stringWidth(value, font, size) <= space:
            return value
        while value and stringWidth(value + "…", font, size) > space:
            value = value[:-1]
        return value + "…"

    page.setFillColor(navy); page.rect(0, height - 92, width, 92, stroke=0, fill=1)
    white, pale = HexColor("#FFFFFF"), HexColor("#B9CADF")
    text(left, height - 46, fitted(c.name, 21, right - left - 120, "DLB"), 21, "DLB", white)
    where = "Made-up company, every number is invented" if c.is_demo else \
        ", ".join(p for p in (f"{c.ticker} on {c.exchange}", c.industry) if p)
    text(left, height - 66, fitted(where, 10, right - left - 120), 10, "DL", pale)
    text(right, height - 47, money(c.price), 21, "DLB", white, "right")
    text(right, height - 66, f"{datetime.date.today():%d %B %Y}", 10, "DL", pale, "right")

    y = height - 124
    for row in simpleSplit(plain(verdict), "DL", 15, right - left)[:4]:
        text(left, y, row, 15, colour=navy); y -= 20
    y -= 12
    step = (right - left) / 3
    for n, (label, value, note) in enumerate(stats[:3]):
        x = left + n * step
        text(x, y, fitted(label, 9, step - 10), 9, colour=grey)
        text(x, y - 21, value, 18, "DLB", navy)
        text(x, y - 35, fitted(note, 9, step - 10), 9, colour=grey)
    y -= 66

    # football field
    text(left, y, "What a share is worth, method by method", 12, "DLB", navy); y -= 18
    bars = [b for b in v.field if b["high"] > 0]
    if bars:
        lows, highs = [b["low"] for b in bars] + [c.price], [b["high"] for b in bars] + [c.price]
        span = (max(highs) - min(lows)) or c.price
        start, end = max(min(lows) - 0.04 * span, 0), max(highs) + 0.04 * span
        x0, x1 = left + 180, right - 46
        at = lambda value: x0 + (value - start) / (end - start) * (x1 - x0)
        top = y
        lane = 27
        for b in bars:
            middle = y - lane / 2
            text(left, middle - 3, b["label"], 10)
            page.setFillColor(colours.get(b["kind"], colours["market"]))
            page.roundRect(at(b["low"]), middle - 6, max(at(b["high"]) - at(b["low"]), 2), 12, 2, stroke=0, fill=1)
            if b["mid"] is not None:
                page.setFillColor(white); page.rect(at(b["mid"]) - 1, middle - 6, 2, 12, stroke=0, fill=1)
            y -= lane
        page.setStrokeColor(navy); page.setLineWidth(1.1); page.setDash(3, 2)
        page.line(at(c.price), top + 1, at(c.price), y); page.setDash()
        for n, b in enumerate(bars):      # labels last, on white, so the price line never crosses a figure
            middle = top - lane * (n + 0.5)
            for x, value, align in ((at(b["low"]) - 5, b["low"], "right"), (at(b["high"]) + 5, b["high"], "left")):
                label = plain(money(value)); wide = stringWidth(label, "DL", 9)
                page.setFillColor(white)
                page.rect(x - wide - 1 if align == "right" else x - 1, middle - 5, wide + 2, 11, stroke=0, fill=1)
                text(x, middle - 3, label, 9, colour=grey, align=align)
        text(at(c.price), y - 11, f"Today {money(c.price)}", 9, "DLB", navy, "centre")
        y -= 38

    def table(x, y, wide, title, heads, rows, stops):
        text(x, y, title, 12, "DLB", navy); y -= 17
        if heads:
            for head, stop in zip(heads, stops):
                text(x + stop * wide, y, head, 8.5, colour=grey, align="left" if stop == 0 else "right")
            y -= 6
        for row in rows:
            page.setStrokeColor(line); page.setLineWidth(0.6); page.line(x, y, x + wide, y)
            y -= 14
            for n, (cell, stop) in enumerate(zip(row, stops)):
                text(x + stop * wide, y, fitted(cell, 9.5, wide * (0.62 if n == 0 else 0.45)), 9.5,
                     "DL" if n < len(row) - 1 or n == 0 else "DLB", align="left" if stop == 0 else "right")
            y -= 6
        return y

    half = (right - left - 26) / 2
    first = table(left, y, half, "What would prove this wrong" if proof else "How the shares compare",
                  ("Assumption", "Used", "Wrong if") if proof else None,
                  proof or [(label, value) for label, value, _ in stats[3:]], (0, .62, 1) if proof else (0, 1))
    second = table(left + half + 26, y, half, "Company figures", None, assumptions, (0, 1))
    y = min(first, second) - 18
    if v.cases:
        weighted = engine.weighted_value([k.value for k in v.cases], [k.weight for k in v.cases])
        rows = [(f"{k.name}: growth {pct(k.growth)}, margin {pct(k.margin)}", f"{k.weight:.0%} likely", money(k.value))
                for k in v.cases] + [("Weighted value", "", money(weighted))]
        y = table(left, y, right - left, "Three scenarios", None, rows, (0, .75, 1)) - 18
    note = insight.saved_note(c.ticker)
    value = v.result.value_per_share if v.result is not None else v.bank.value if v.bank is not None else None
    if note.strip() and value is not None:
        text(left, y, f"My view: the shares look {insight.verdict(value, c.price)}", 12, "DLB", navy); y -= 16
        for row in simpleSplit(plain(" ".join(note.split())), "DL", 9.5, right - left):
            if y < 60:
                break
            text(left, y, row, 9.5); y -= 13
    source = "Every figure is invented." if c.is_demo else "Figures: Yahoo Finance, which can be late or wrong."
    page.setStrokeColor(line); page.line(left, 50, right, 50)
    text(left, 36, f"Made with DealLens. {source}", 8.5, colour=grey)
    text(left, 24, "For education only. This is not investment advice.", 8.5, colour=grey)
    page.showPage(); page.save()
    return buffer.getvalue()
