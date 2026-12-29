"""How money and percentages are written."""
from __future__ import annotations

SYMBOLS = {"USD": "$", "GBP": "£", "EUR": "€", "JPY": "¥", "INR": "₹", "HKD": "HK$", "CAD": "C$",
           "AUD": "A$", "ILS": "₪", "ZAR": "R", "CHF": "CHF ", "SEK": "SEK ", "KWD": "KD "}


def symbol(currency: str) -> str:
    return SYMBOLS.get(currency, f"{currency} ")


def money_formatter(currency: str):
    sym = symbol(currency)

    def money(value: float) -> str:
        sign = "−" if value < 0 else ""
        value = abs(value)
        return f"{sign}{sym}{value:,.0f}" if value >= 1000 else f"{sign}{sym}{value:,.2f}"

    return money


def big_formatter(currency: str):
    sym = symbol(currency)

    def big(value: float | None) -> str:
        if value is None:
            return "n/a"
        sign = "−" if value < 0 else ""
        value = abs(value)
        for size, suffix in ((1e12, "tn"), (1e9, "bn"), (1e6, "m")):
            if value >= size:
                return f"{sign}{sym}{value / size:,.1f}{suffix}"
        return f"{sign}{sym}{value:,.0f}"

    return big


def md(text: str) -> str:
    """Stop Streamlit reading dollar signs as maths."""
    return text.replace("$", "\\$")


def pct(value: float, places: int = 1) -> str:
    return f"{value * 100:.{places}f}%".replace("-", "−")
