"""Stories, evidence, the pitch, and the view in links and the PDF."""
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


def test_pitch_uses_side_reason_evidence_and_story():
    app = open_app("ACME")
    assert "Pick a side" in page_text(app)
    app.session_state["ACME|stance"] = "Buy"
    app.session_state["ACME|note"] = "Margins are recovering."
    app.run()
    app.checkbox[0].check().run()
    app.multiselect(key="ACME|picked").set_value(["Shared story"]).run()
    text = written(app)
    assert not app.exception
    assert "ACME) at $20.00: BUY" in text and "Margins are recovering." in text
    assert "What supports it:" in text and "Shared story (Small Site" in text and "I'd change my mind if" in text


def test_app_questions_a_view_the_sliders_contradict():
    app = open_app("DEMO")
    app.session_state["DEMO|stance"] = "Avoid"
    app.run()
    assert "Which slider is too generous?" in page_text(app)


def test_bank_can_have_a_view():
    app = open_app("BANK.L")
    app.session_state["BANK.L|stance"] = "Wait"
    app.run()
    assert not app.exception and "return on equity" in written(app)


def test_view_travels_in_the_link():
    from urllib.parse import parse_qsl

    from streamlit.testing.v1 import AppTest
    from tests.test_app import APP
    app = open_app("DEMO")
    app.session_state["DEMO|stance"], app.session_state["DEMO|note"] = "Buy", "Cash & margins"
    app.run()
    other = AppTest.from_file(APP, default_timeout=60)
    for name, value in parse_qsl(link_query(app)):
        other.query_params[name] = value
    other.run()
    assert not other.exception and "Cash & margins" in written(other)


def test_evidence_follows_the_numbers():
    app = open_app("DEMO")
    good = [c.label for c in app.checkbox if "|for|" in c.key]
    assert any("above the price" in g for g in good)
    app.checkbox(key="DEMO|for|value").check().run()
    slider(app, "Growth").set_value(6.0).run()
    assert app.checkbox(key="DEMO|for|value").value          # a tick survives new wording
    slider(app, "Growth").set_value(-10.0).run()
    assert not any("above the price" in c.label for c in app.checkbox if "|for|" in c.key)
    assert insight.age(0).endswith("days ago")
