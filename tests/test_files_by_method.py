"""The PDF and Excel files must work whichever method leads."""
import pytest

import export
from tests.test_app import fake, open_app  # noqa: F401


@pytest.mark.parametrize("ticker, key", [("ACME", "cash"), ("ACME", "ebitda"), ("ACME", "earnings"), ("BURN", "sales"),
                                         ("BANK.L", "roe"), ("BANK.L", "earnings")])
def test_pdf_and_excel(ticker, key, monkeypatch):
    import sys
    import app as page
    seen = {}
    real = export.file_stem
    monkeypatch.setattr(export, "file_stem", lambda view: seen.update(view=view) or real(view))
    app = open_app(ticker)
    app.pills(key=f"{ticker}|method").set_value(key).run()
    assert not app.exception and seen["view"].choice.key == key
    assert page.pdf_for(seen["view"])[:4] == b"%PDF"
    assert export.excel_model(seen["view"])[:2] == b"PK"
