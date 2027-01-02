"""The study's figures, sums and page."""
from statistics import median

import study
from tests.test_app import fake, page_text  # noqa: F401
from tests.test_extras import visit


def test_the_sums_behind_the_headline():
    found = study.rows()
    counts = {v: sum(r.verdict == v for r in found) for v in ("hopeful", "right", "gloomy")}
    assert (len(found), counts) == (128, {"hopeful": 67, "right": 18, "gloomy": 43})
    assert len({r.ticker for r in found}) == 128
    assert round(median(r.bet for r in found)) == 10 and round(median(r.actual for r in found if r.actual is not None)) == 5


def test_verdict_edges():
    make = lambda bet, actual: study.Row("X", "X", "2023-03", bet, actual, 0).verdict
    assert [make(10, 8), make(10, 7.9), make(10, 12), make(10, 12.1), make(10, None)] == ["right", "hopeful", "right", "gloomy", "hopeful"]


def test_page_and_filter():
    app = visit(view="study")
    assert not app.exception and "67 of 128" in page_text(app) and "Where it is weak" in [e.label for e in app.expander]
    app.segmented_control(key="study_group").set_value("UK").run()
    assert not app.exception and "30 of 59" in page_text(app)


def test_company_page_links_to_the_study():
    from tests.test_app import open_app
    app = open_app("DEMO")
    app.segmented_control(key="DEMO|tool").set_value("Was the market right?").run()
    app.button(key="see_study").click().run()
    assert not app.exception and "67 of 128" in page_text(app)
