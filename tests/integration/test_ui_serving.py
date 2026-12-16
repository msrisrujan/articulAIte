"""`make start`: the backend serves the built UI on one local address, with page rules a
browser enforces. Uses a small stand-in build folder, so no Node build is needed here."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import FakeStt
from fastapi.testclient import TestClient

from app.main import create_app
from app.security.headers import CONTENT_SECURITY_POLICY
from app.settings import Settings
from app.ui import UiNotBuilt

pytestmark = pytest.mark.security

PAGE = "<!doctype html><title>ArticulAIte</title><div id=root></div>"


@pytest.fixture
def built(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(PAGE)
    (dist / "assets" / "index-abc123.js").write_text("console.log('ui')")
    (dist / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (tmp_path / "secret.txt").write_text("outside the build folder")
    return dist


def serve(settings: Settings, gateway, **changes) -> TestClient:  # type: ignore[no-untyped-def]
    app = create_app(settings.model_copy(update=changes), gateway, stt=FakeStt(), start_worker=False)
    client = TestClient(app, base_url="http://127.0.0.1")
    client.headers["x-articulaite-token"] = app.state.local_token
    return client


def test_the_backend_serves_the_built_ui_and_lets_the_ui_route(settings, factory, gateway, built):
    with serve(settings, gateway, serve_ui=True, ui_dir=built) as c:
        home = c.get("/")
        assert home.status_code == 200 and home.text == PAGE
        assert home.headers["content-type"].startswith("text/html")
        assert home.headers["cache-control"] == "no-cache"
        # A page address the UI routes itself (a reload on any screen) gets the entry page.
        for path in ("/history", "/sessions/abc/report", "/rubrics/technical/0.1.1", "/settings/"):
            r = c.get(path)
            assert r.status_code == 200 and r.text == PAGE, path
            assert r.headers["cache-control"] == "no-cache"
        asset = c.get("/assets/index-abc123.js")
        assert asset.status_code == 200 and asset.text == "console.log('ui')"
        assert "javascript" in asset.headers["content-type"]
        assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert c.get("/favicon.svg").headers["cache-control"] == "no-cache"
        assert c.head("/").status_code == 200
        # A missing file is a 404, never the entry page dressed up as a script.
        for path in ("/assets/index-old.js", "/assets/gone", "/robots.txt", "/old/app.CSS", "/index.htm"):
            assert c.get(path).status_code == 404, path
        # The API still answers as the API: data for known routes, JSON 404 for unknown ones.
        assert c.get("/api/v1/health").json()["status"]
        for path in ("/api/v1/no-such-route", "/api", "/api/"):
            missing = c.get(path)
            assert missing.status_code == 404 and PAGE not in missing.text, path
            assert missing.headers["content-type"].startswith("application/json"), path
        assert c.post("/history", json={}).status_code == 405


def test_only_files_inside_the_build_folder_are_served(settings, factory, gateway, built, tmp_path):
    (built / "link.txt").symlink_to(tmp_path / "secret.txt")
    (built / "linked").symlink_to(tmp_path, target_is_directory=True)
    with serve(settings, gateway, serve_ui=True, ui_dir=built) as c:
        for path in (
            "/../secret.txt",
            "/%2e%2e/secret.txt",
            "/..%2fsecret.txt",
            "/assets/../../secret.txt",
            "/assets/%2e%2e/%2e%2e/secret.txt",
            "/link.txt",
            "/linked/secret.txt",
            "//etc/passwd",
            "/%2fetc%2fpasswd",
            "/..%5csecret.txt",
        ):
            r = c.get(path)
            assert "outside the build folder" not in r.text and "root:" not in r.text, path
            assert r.status_code in (200, 404), path
            if r.status_code == 200:
                assert r.text == PAGE, path  # the entry page, nothing else
        # The data folder is not under the build folder, so nothing in it has an address.
        token = (settings.data_dir / "local-token").read_text()
        for path in (
            "/local-token",
            "/data/local-token",
            "/articulaite.sqlite3",
            "/../data/articulaite.sqlite3",
        ):
            r = c.get(path)
            assert token not in r.text and b"SQLite format" not in r.content, path


def test_pages_carry_the_browser_rules_and_api_data_is_never_cached(settings, factory, gateway, built):
    with serve(settings, gateway, serve_ui=True, ui_dir=built) as c:
        page = c.get("/history")
        csp = page.headers["content-security-policy"]
        assert csp == CONTENT_SECURITY_POLICY
        rules = dict(part.split(" ", 1) for part in csp.split("; "))
        assert rules["default-src"] == "'self'" and rules["script-src"] == "'self'"
        assert rules["connect-src"] == "'self'" and rules["object-src"] == "'none'"
        assert rules["frame-ancestors"] == "'none'" and rules["base-uri"] == "'none'"
        assert (
            "unsafe-inline" not in csp and "unsafe-eval" not in csp and "http" not in csp and "*" not in csp
        )
        assert page.headers["x-content-type-options"] == "nosniff"
        assert page.headers["x-frame-options"] == "DENY"
        assert page.headers["referrer-policy"] == "no-referrer"
        assert page.headers["permissions-policy"].startswith("microphone=(self), camera=()")
        assert c.get("/assets/index-abc123.js").headers["x-content-type-options"] == "nosniff"
        for path in ("/api/v1/health", "/api/v1/local-token", "/api/v1/sessions", "/api/v1/no-such-route"):
            r = c.get(path)
            assert r.headers["cache-control"] == "no-store", path
            assert r.headers["x-content-type-options"] == "nosniff", path
            assert "access-control-allow-origin" not in r.headers, path
        # A refusal by the local guard carries them too.
        refused = c.get("/api/v1/health", headers={"host": "evil.example"})
        assert refused.status_code == 421 and refused.headers["cache-control"] == "no-store"
        assert refused.headers["x-content-type-options"] == "nosniff"


def test_the_served_ui_may_change_data_and_other_pages_may_not(settings, factory, gateway, built):
    with serve(settings, gateway, serve_ui=True, ui_dir=built, port=8765) as c:
        for origin in ("http://127.0.0.1:8765", "http://localhost:8765"):
            ok = c.put("/api/v1/settings", json={"tts_rate": 0.9}, headers={"origin": origin})
            assert ok.status_code == 200, (origin, ok.text)
        for origin in ("http://127.0.0.1:9999", "https://127.0.0.1:8765", "http://evil.example", "null"):
            r = c.put("/api/v1/settings", json={"tts_rate": 1.5}, headers={"origin": origin})
            assert r.status_code == 403 and r.json()["code"] == "bad_origin", origin
        no_token = c.put(
            "/api/v1/settings",
            json={"tts_rate": 1.5},
            headers={"origin": "http://127.0.0.1:8765", "x-articulaite-token": "guess"},
        )
        assert no_token.status_code == 403 and no_token.json()["code"] == "bad_token"
        assert c.get("/api/v1/settings").json()["playback"]["rate"] == 0.9


def test_without_the_switch_no_page_is_served_and_its_own_address_is_not_an_origin(
    settings, factory, gateway, built
):
    with serve(settings, gateway, ui_dir=built, port=8765) as c:
        assert c.get("/").status_code == 404
        assert c.get("/assets/index-abc123.js").status_code == 404
        r = c.put("/api/v1/settings", json={"tts_rate": 0.9}, headers={"origin": "http://127.0.0.1:8765"})
        assert r.status_code == 403 and r.json()["code"] == "bad_origin"
        assert c.get("/api/v1/health").headers["cache-control"] == "no-store"


def test_starting_with_the_switch_before_the_ui_is_built_says_what_to_run(
    settings, factory, gateway, tmp_path
):
    with pytest.raises(UiNotBuilt, match="make start"):
        create_app(
            settings.model_copy(update={"serve_ui": True, "ui_dir": tmp_path / "nothing-here"}),
            gateway,
            stt=FakeStt(),
            start_worker=False,
        )


def test_the_api_description_does_not_change_with_the_switch(settings, factory, gateway, built):
    with serve(settings, gateway) as plain, serve(settings, gateway, serve_ui=True, ui_dir=built) as ui:
        assert plain.get("/api/openapi.json").json() == ui.get("/api/openapi.json").json()
