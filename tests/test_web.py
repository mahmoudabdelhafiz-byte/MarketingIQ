from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from test_production_asgi import _valid_production_env

from marketingiq.api.app import create_app
from marketingiq.api.production import create_production_app
from marketingiq.domain.models import Base

SECRET = "a-secure-test-secret-that-is-long-enough"


def _client(tmp_path) -> TestClient:
    url = f"sqlite+pysqlite:///{tmp_path / 'web.db'}"
    Base.metadata.create_all(create_engine(url))
    return TestClient(create_app(url, SECRET))


def test_root_serves_the_public_homepage(tmp_path):
    client = _client(tmp_path)

    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "/static/home.js" in page.text and "ReachFits" in page.text
    assert "{{" not in page.text
    assert 'href="/app"' in page.text
    home = client.get("/static/home.js").text
    assert "innerHTML" not in home and 'location.replace("/app"' in home
    assert client.get("/static/home.css").status_code == 200


def test_brand_comes_from_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_NAME", "Leadwise <b>")
    monkeypatch.setenv("APP_OWNER", "Acme Holding")
    monkeypatch.setenv("APP_CONTACT_URL", "javascript:alert(1)")
    client = _client(tmp_path)

    home = client.get("/").text
    assert "Leadwise &lt;b&gt;" in home and "ReachFits" not in home
    assert "Acme Holding" in home
    assert "javascript:" not in home  # unsafe links fall back to the default
    app_page = client.get("/app").text
    assert '<meta name="app-name" content="Leadwise &lt;b&gt;"' in app_page


def test_app_path_serves_the_operator_interface(tmp_path):
    client = _client(tmp_path)

    page = client.get("/app")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "/static/app.js" in page.text
    assert "{{" not in page.text

    script = client.get("/static/app.js")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert "innerHTML" not in script.text.replace("never innerHTML", "")

    assert client.get("/static/app.css").status_code == 200
    assert client.get("/static/missing.js").status_code == 404


def test_unsubscribe_without_public_url_is_not_available(tmp_path):
    client = _client(tmp_path)

    assert client.get("/unsubscribe", params={"t": "anything.here"}).status_code == 404
    assert client.post("/unsubscribe", params={"t": "anything.here"}).status_code == 404


def test_production_interface_has_content_security_policy(monkeypatch):
    _valid_production_env(monkeypatch)
    client = TestClient(create_production_app())

    response = client.get("/")
    assert response.status_code == 200
    policy = response.headers["content-security-policy"]
    assert "script-src 'self'" in policy
    assert "frame-ancestors 'none'" in policy
    assert client.get("/docs").status_code == 404


def test_booking_page_and_public_booking_api(tmp_path):
    client = _client(tmp_path)
    page = client.get("/book/sara")
    assert page.status_code == 200 and "/static/book.js" in page.text and "{{" not in page.text
    script = client.get("/static/book.js").text
    assert "innerHTML" not in script
    assert client.get("/api/v1/public/booking/nobody").status_code == 404


def test_calendar_callback_redirects_back_to_meetings(tmp_path):
    client = _client(tmp_path)
    denied = client.get(
        "/api/v1/calendar/oauth/google/callback?error=access_denied", follow_redirects=False
    )
    assert denied.status_code == 303
    assert denied.headers["location"] == "/app#/meetings/not-connected"
    forged = client.get(
        "/api/v1/calendar/oauth/google/callback?code=x&state=forged", follow_redirects=False
    )
    assert forged.headers["location"] == "/app#/meetings/calendar-link-expired"


def test_two_word_names_split_for_the_accent_colour():
    from marketingiq.branding import load_brand

    assert load_brand({"APP_NAME": "ReachFits"}).name_parts() == ("Reach", "Fits")
    assert load_brand({"APP_NAME": "Leadwise"}).name_parts() == ("Leadwise", "")
