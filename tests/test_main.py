import asyncio
import json
from datetime import date
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from app import posts, tesla
from app.config import get_settings
from app.database import get_db
from app.main import CONTENT_SECURITY_POLICY, app
from app.templating import absolute_url


def request(method, path, headers=None):
    """Send one request straight to the ASGI app and collect the response.

    The test client that ships with FastAPI needs an HTTP package this project
    doesn't otherwise use, so this speaks ASGI directly instead.
    """
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": b"", "root_path": "",
        "headers": [(b"host", b"testserver")]
        + [(name.encode(), value.encode()) for name, value in (headers or {}).items()],
        "client": ("127.0.0.1", 1234), "server": ("testserver", 80),
    }
    response = SimpleNamespace(status=None, headers={}, body=b"")

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            response.status = message["status"]
            response.headers = {k.decode().lower(): v.decode() for k, v in message["headers"]}
        elif message["type"] == "http.response.body":
            response.body += message.get("body", b"")

    try:
        asyncio.run(app(scope, receive, send))
    except Exception:
        # Starlette re-raises an unhandled error after sending the 500, so the
        # server can log it. Only swallow it once that response has gone out.
        if response.status is None:
            raise
    return response


class FakeDb:
    """Stands in for the request's session; fails every query when given an error."""

    def __init__(self, error=None):
        self.error = error

    def execute(self, statement, params=None):
        if self.error:
            raise self.error

    def rollback(self):
        pass


def sample_dashboard():
    """What tesla.get_dashboard() returns, with made-up numbers."""
    def month(year, number, charging, other):
        return {"month": f"{year}-{number:02d}", "label": f"{number}月",
                "name": f"{year} 年 {number} 月", "year": year,
                "charging_cost": charging, "non_charging_cost": other, "total": charging + other}

    def period(**values):
        return {"start_date": "2026-12-01", "end_date": "2026-12-31", "is_partial": False,
                "total_cost": 996.0, "km_driven": 769, "measured_from": "2026-11-28",
                "measured_to": "2026-12-26", "energy_cost_per_km": 1.04,
                "total_cost_per_km": 1.3, "kwh_per_100km": 15.2, **values}

    no_span = dict.fromkeys(("km_driven", "measured_from", "measured_to", "energy_cost_per_km",
                             "total_cost_per_km", "kwh_per_100km"))
    ticks = [{"value": v, "label": label} for v, label in ((0, "0"), (1000, "1K"), (2000, "2K"))]
    axis = {"ticks": ticks, "max": 2000}
    data = {
        "stats": {"total_cost": 179392.0, "charging_cost": 33818.0, "non_charging_cost": 145574.0,
                  "avg_price_per_kwh": 7.09, "odometer_km": 28799, "cost_per_km": 6.23,
                  "charging_cost_per_km": 1.17, "non_charging_cost_per_km": 5.05},
        "data_coverage": {"charging_start_date": "2024-12-28", "expenses_start_date": "2024-12-28",
                          "last_updated": "2026-12-26"},
        "period_summary": {
            "current_month": period(is_partial=True, cost_per_km_change_pct=-96.7),
            "trailing_90_days": period(),
            "trailing_365_days": period(**no_span),
        },
        "monthly_costs": {
            "months": [month(2026, n, 100.0 * n, 199.0) for n in range(1, 13)],
            "axis": axis, "charging_axis": axis,
        },
        "charging_providers": [
            {"provider": "TESLA", "avg_price_per_kwh": 7.89, "sessions": 62},
            {"provider": "Evalue", "avg_price_per_kwh": 0.0, "sessions": 4},
        ],
        "recent_charging": [
            {"charge_date": "2026-12-21", "provider": "Evalue", "amount": 54, "kwh": 6.81},
            {"charge_date": "2026-12-20", "provider": "TESLA", "amount": 175, "kwh": 25.0},
        ],
    }
    data["study"] = tesla.build_study(
        data["stats"], data["monthly_costs"], data["charging_providers"],
        [{"item": "Toll", "amount": 142574}, {"item": "Dash cam", "amount": 3000}],
        [{"year": 2025, "amount": 40000}, {"year": 2026, "amount": 30000}],
    )
    return data


@pytest.fixture
def use_db():
    def install(db):
        app.dependency_overrides[get_db] = lambda: db

    yield install
    app.dependency_overrides.clear()


def test_pages_carry_the_security_headers():
    headers = request("GET", "/").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in headers["permissions-policy"]


def test_only_the_home_page_and_articles_are_indexable():
    assert request("GET", "/nope").headers["x-robots-tag"] == "noindex, nofollow"
    assert request("GET", "/static/css/style.css").headers["x-robots-tag"] == "noindex, nofollow"
    home = request("GET", "/")
    assert home.headers["x-robots-tag"] == "all"
    assert b'<meta name="robots"' not in home.body
    assert f'<link rel="canonical" href="{absolute_url("/")}">'.encode() in home.body


def test_pages_are_light_only():
    body = request("GET", "/").body.decode()
    assert '<html lang="en">' in body
    assert "theme-toggle" not in body and "theme.js" not in body


def test_home_lists_every_article_newest_first():
    body = request("GET", "/").body.decode()
    positions = [body.index(f'href="{post.url}"') for post in posts.get_posts()]
    assert positions == sorted(positions)
    assert 'class="post-list"' in body


def test_the_about_page_is_unlisted():
    about = request("GET", "/about/")
    assert about.status == 200
    assert about.headers["x-robots-tag"] == "noindex, nofollow"
    assert b'<meta name="robots" content="noindex, nofollow">' in about.body
    # Nothing points at it: not the navigation, the home page or the sitemap.
    assert b"/about/" not in about.body
    assert b"/about/" not in request("GET", "/").body
    assert b"/about/" not in request("GET", "/sitemap.xml").body


def test_pages_are_cached_briefly_and_static_files_for_a_year():
    assert request("GET", "/").headers["cache-control"] == "public, max-age=60"
    static = request("GET", "/static/css/style.css")
    assert static.headers["cache-control"] == "public, max-age=31536000"


@pytest.mark.parametrize("method, path, headers", [
    ("GET", "/", {"x-api-key": "anything"}),   # fetched with a personal key
    ("GET", "/nope", None),                    # not a 200
    ("GET", "/robots.txt", None),              # neither a page nor a static file
    ("POST", "/", None),                       # not a GET
])
def test_other_responses_are_not_marked_cacheable(method, path, headers):
    assert "cache-control" not in request(method, path, headers).headers


def test_head_answers_like_get_without_a_body():
    get, head = request("GET", "/"), request("HEAD", "/")
    assert head.status == 200
    assert head.body == b""
    assert head.headers["content-type"] == get.headers["content-type"]
    assert head.headers["content-length"] == str(len(get.body))
    assert head.headers["cache-control"] == get.headers["cache-control"]


def test_head_on_a_route_without_get_is_still_405():
    assert request("HEAD", "/api/tesla/odometer").status == 405


def test_missing_trailing_slash_redirects_permanently():
    response = request("GET", "/mytesla")
    assert response.status == 308
    assert urlsplit(response.headers["location"]).path == "/mytesla/"


@pytest.mark.parametrize("path", [
    "/kintone", "/kintone/", "/kintone/kintone-lock-fields-by-status/",
])
def test_removed_kintone_guides_are_410_and_unlinked(path):
    response = request("GET", path)
    assert response.status == 410
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert b"Page Removed" in response.body
    assert b"/kintone" not in request("GET", "/").body
    assert b"/kintone" not in request("GET", "/sitemap.xml").body


def test_a_category_serves_its_list_and_articles(tmp_path, monkeypatch):
    """No category is configured now, so check the article pages with one."""
    category = posts.Category(label="Notes", image="images/share.png", image_alt="Banner")
    monkeypatch.setattr(posts, "CATEGORIES", {"notes": category})
    monkeypatch.setattr(posts, "POSTS_DIR", tmp_path)
    (tmp_path / "hello.md").write_text(
        "---\ntitle: Hello\ndate: 2026-11-04\ncategory: notes\n---\n\nHi.\n", encoding="utf-8"
    )
    monkeypatch.setattr(app.router, "routes", list(app.router.routes))
    posts.register_routes(app)

    listing = request("GET", "/notes/")
    assert listing.headers["x-robots-tag"] == "all"
    assert 'href="/notes/hello/"' in listing.body.decode()
    assert request("GET", "/notes/nope/").headers["x-robots-tag"] == "noindex, nofollow"
    article = request("GET", "/notes/hello/")
    assert article.headers["x-robots-tag"] == "all"
    body = article.body.decode()
    image = body.index('<img class="post-image" src="/static/images/share.png')
    assert body.index("<h1>") < image < body.index('<div class="post-content">')


def test_unknown_page_gets_the_html_error_page():
    response = request("GET", "/nope")
    assert response.status == 404
    assert response.headers["content-type"].startswith("text/html")
    assert b"Page Not Found" in response.body


def test_unknown_api_path_stays_json():
    response = request("GET", "/api/nope")
    assert response.status == 404
    assert json.loads(response.body) == {"detail": "Not Found"}


def test_status_codes_without_an_error_page_stay_json():
    response = request("POST", "/")
    assert response.status == 405
    assert json.loads(response.body) == {"detail": "Method Not Allowed"}
    assert response.headers["allow"] == "GET"


def test_dashboard_is_in_chinese_but_keeps_provider_names(use_db, monkeypatch):
    monkeypatch.setattr("app.main.tesla.get_dashboard", lambda db: sample_dashboard())
    use_db(FakeDb())
    response = request("GET", "/mytesla/")
    assert response.status == 200
    body = response.body.decode()
    assert '<html lang="zh-Hant-TW">' in body
    assert "<td>TESLA</td>" in body and "<td>Evalue</td>" in body
    # Known expense items are translated; any other is shown as recorded.
    assert "<span>通行費</span>" in body and "<span>Dash cam</span>" in body
    assert "資料不足" in body
    # The study's sentences carry the live figures.
    assert "充電占 <strong>19%</strong>" in body
    assert "省下 <strong>NT$ 33,400</strong>" in body
    assert "保費逐年下降，第 2 年比第 1 年少了 25%。" in body


def test_dashboard_without_records_leaves_the_study_out(use_db, monkeypatch):
    data = sample_dashboard()
    data["stats"] = dict.fromkeys(data["stats"], 0)
    data["monthly_costs"] = {"months": [], "axis": {"ticks": [], "max": 0},
                             "charging_axis": {"ticks": [], "max": 0}}
    data["charging_providers"] = []
    data["study"] = tesla.build_study(data["stats"], data["monthly_costs"], [], [], [])
    monkeypatch.setattr("app.main.tesla.get_dashboard", lambda db: data)
    use_db(FakeDb())
    response = request("GET", "/mytesla/")
    assert response.status == 200
    assert "重點結論" not in response.body.decode()


def test_unhandled_error_on_a_page_is_a_generic_html_500(use_db):
    use_db(FakeDb(error=RuntimeError("secret detail")))
    response = request("GET", "/mytesla/")
    assert response.status == 500
    assert response.headers["content-type"].startswith("text/html")
    assert b"Internal Server Error" in response.body
    assert b"secret detail" not in response.body
    assert response.headers["cache-control"] == "no-store"
    # The handler runs outside the header middleware and sets these itself.
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"


def test_unhandled_error_on_the_api_is_a_generic_json_500(use_db):
    use_db(FakeDb(error=RuntimeError("secret detail")))
    response = request(
        "DELETE", "/api/tesla/odometer/latest",
        {"x-api-key": get_settings().shortcut_api_key},
    )
    assert response.status == 500
    assert json.loads(response.body) == {"detail": "Internal Server Error"}
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_health_reports_ok_when_the_database_answers(use_db):
    use_db(FakeDb())
    response = request("GET", "/health")
    assert response.status == 200
    assert json.loads(response.body) == {"status": "ok", "database": "ok"}


def test_health_is_503_when_the_database_is_unreachable(use_db):
    use_db(FakeDb(error=ConnectionError("down")))
    response = request("GET", "/health")
    assert response.status == 503
    assert json.loads(response.body) == {"status": "degraded", "database": "unreachable"}


def test_robots_txt_blocks_ai_training_crawlers_but_not_search():
    response = request("GET", "/robots.txt")
    assert response.status == 200
    assert response.headers["content-type"].startswith("text/plain")
    text = response.body.decode()
    blocked, _, everyone = text.partition("User-agent: *")
    assert "User-agent: GPTBot\n" in blocked and "Disallow: /\n" in blocked
    assert "OAI-SearchBot" not in text and "PerplexityBot" not in text
    assert "Allow: /\n" in everyone
    assert f"Sitemap: {absolute_url('/sitemap.xml')}\n" in everyone


def test_sitemap_lists_the_indexable_pages_with_escaped_urls(monkeypatch):
    monkeypatch.setattr(posts, "sitemap_entries", lambda: [
        ("/notes/", date(2026, 11, 10)),
        ("/notes/a&b/", date(2026, 11, 4)),
    ])
    response = request("GET", "/sitemap.xml")
    assert response.status == 200
    assert response.headers["content-type"] == "application/xml"
    xml = response.body.decode()
    assert f"<url><loc>{absolute_url('/')}</loc></url>" in xml
    assert (f"<url><loc>{absolute_url('/notes/')}</loc>"
            "<lastmod>2026-11-10</lastmod></url>") in xml
    assert "/notes/a&amp;b/</loc><lastmod>2026-11-04</lastmod>" in xml


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_are_not_served(path):
    assert request("GET", path).status == 404


def test_large_responses_are_compressed_on_request():
    response = request("GET", "/", {"accept-encoding": "gzip"})
    assert response.headers["content-encoding"] == "gzip"
    assert response.body[:2] == b"\x1f\x8b"


def test_the_preloaded_font_is_the_one_the_stylesheet_uses():
    name = "fonts/nunito-v32-latin.woff2"
    assert f'href="/static/{name}"' in request("GET", "/").body.decode()
    assert f'url("../{name}")' in request("GET", "/static/css/style.css").body.decode()
    font = request("GET", f"/static/{name}")
    assert (font.status, font.body[:4]) == (200, b"wOF2")
