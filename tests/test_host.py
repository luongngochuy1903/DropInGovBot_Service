"""The pip package must be able to serve its widget to a Python host app."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from govbot.host import WEB_DIR, mount, script_tag


def make_client():
    app = FastAPI()

    @app.get("/api/ping")
    def ping():
        return {"ok": True}

    mount(app)
    return TestClient(app)


def test_widget_files_are_served_with_javascript_mime_and_no_cache():
    c = make_client()
    for name in ("widget.js", "core.js", "blocks.js", "styles.js", "mock-transport.js", "http-transport.js"):
        r = c.get(f"/govbot/{name}")
        assert r.status_code == 200, name
        assert "javascript" in r.headers["content-type"], name
        assert r.headers["cache-control"] == "no-cache"


def test_mount_does_not_shadow_host_routes_and_unknown_files_404():
    c = make_client()
    assert c.get("/api/ping").json() == {"ok": True}
    assert c.get("/govbot/nope.js").status_code == 404


def test_custom_mount_path_and_script_tag():
    app = FastAPI()
    mount(app, "/assistant")
    assert TestClient(app).get("/assistant/widget.js").status_code == 200
    assert script_tag("/assistant") == '<script type="module" src="/assistant/widget.js"></script>'


def test_every_module_the_widget_imports_ships_in_the_package():
    text = (WEB_DIR / "widget.js").read_text("utf-8")
    for name in ("core.js", "blocks.js", "styles.js", "mock-transport.js", "http-transport.js"):
        assert f"./{name}" in text and (WEB_DIR / name).exists()
