"""Stories, and your view in plain words."""
import pytest

import data
import insight
from tests.test_app import fake, open_app, page_text, slider  # noqa: F401  (fake is a fixture)
from tests.test_extras import link_query


def written(app):
    return app.code[0].value if app.code else ""


def test_stories_are_ranked_and_filtered():
    own, industry, failed = data.stories("Acme Test Machines Inc", "", ("Testpeer 1 Corp",))
    assert [s.publisher for s in own] == ["Reuters", "Small Site", "Motley Fool"] and not failed
    assert own[0].title.startswith("Acme Test Machines makes")       # searched without "Inc"
    assert "Shared story" not in [s.title for s in industry]         # shown once only
    assert all(s.link.startswith("https://") for s in own + industry)


def test_headlines_are_escaped_and_linked():
    text = page_text(open_app("ACME"))
    assert "makes &lt;b&gt;news&lt;/b&gt;" in text and 'href="https://example.com/a"' in text
    assert "javascript:" not in text


def test_failed_news_leaves_the_rest_working():
    app = open_app("BURN")
    assert "Some stories couldn't be loaded" in page_text(app)


def test_your_view_is_off_the_page():
    app = open_app("DEMO")
    assert not app.exception and "Your view" not in page_text(app)
    app.session_state["DEMO|note"] = "An old reason"
    app.run()
    assert "old" not in link_query(app).lower()


@pytest.fixture
def view_on(monkeypatch):
    monkeypatch.setattr(insight, "SHOW_VIEW", True)


def test_market_is_right_gives_todays_price(view_on):
    app = open_app("DEMO")
    app.button(key="DEMO|future|The market is right").click().run()
    assert not app.exception
    assert "fairly priced" in written(app) and app.button(key="DEMO|future|The market is right").disabled
    assert abs(slider(app, "Growth").value - 1.3) < 0.11            # the main slider moved too


def test_choosing_a_future_changes_the_view_and_the_page(view_on):
    app = open_app("DEMO")
    app.button(key="DEMO|future|Better than the past").click().run()
    text = written(app)
    assert not app.exception and "shares are cheap" in text and "I think it grows 9.1% a year" in text
    assert "I'm wrong if cash flow grows 1.3% a year or does worse" in text
    assert "Add your reason" in page_text(app)
    app.text_area(key="DEMO|note").input("New shops are opening.").run()
    assert "My reason: New shops are opening." in written(app) and "Add your reason" not in page_text(app)


def test_a_story_can_back_the_view(view_on):
    app = open_app("ACME")
    app.selectbox(key="ACME|picked").set_value("Shared story").run()
    assert not app.exception and "In the news: Shared story (Small Site" in written(app)


def test_expensive_shares_read_the_right_way_round(view_on):
    app = open_app("DEMO")
    slider(app, "Growth").set_value(-8.0).run()
    text = written(app)
    assert "shares are expensive" in text and "shrinks 8.0% a year" in text and "or does better" in text


def test_bank_can_have_a_view(view_on):
    app = open_app("BANK.L")
    app.button(key="BANK.L|future|Profits rise by a quarter").click().run()
    assert not app.exception and "a year on shareholders' money. I expect" in written(app)


def test_reason_travels_in_the_link(view_on):
    from urllib.parse import parse_qsl

    from streamlit.testing.v1 import AppTest
    from tests.test_app import APP
    app = open_app("DEMO")
    app.text_area(key="DEMO|note").input("Cash & margins").run()
    other = AppTest.from_file(APP, default_timeout=60)
    for name, value in parse_qsl(link_query(app)):
        other.query_params[name] = value
    other.run()
    assert not other.exception and "Cash & margins" in written(other)
