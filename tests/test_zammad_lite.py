"""The lite profile's Zammad stand-in must accept exactly what the workflows send."""
import pytest

import zammad_lite


@pytest.fixture
def store(tmp_path):
    return zammad_lite.Store(str(tmp_path / "tickets.json"))


def test_ticket_with_article_gets_zammad_like_number(store):
    t = store.create_ticket({"title": "Onboarding: A B", "group": "IT-Onboarding",
                             "customer_id": "guess:m@lab.internal",
                             "article": {"subject": "x", "body": "<p>hi</p>", "internal": False}})
    assert t["number"] == "31002"
    assert t["customer"] == "m@lab.internal"
    assert len(store.data["articles"]) == 1


def test_article_for_unknown_ticket_is_rejected(store):
    with pytest.raises(LookupError):
        store.add_article({"ticket_id": 99, "body": "x"})


def test_data_survives_restart(store):
    store.create_ticket({"title": "persisted"})
    again = zammad_lite.Store(store.path)
    assert again.ticket(1)["title"] == "persisted"


def test_index_escapes_html(store):
    store.create_ticket({"title": "<script>alert(1)</script>", "article": {"body": "<img src=x onerror=alert(1)>"}})
    page = zammad_lite.render_index(store).decode()
    assert "<script>alert" not in page
    assert "&lt;script&gt;" in page
    assert "<img" not in page
