"""Helpers for Python host apps (FastAPI / Starlette): serve the GovBot widget files from this package.

    from govbot.host import mount
    mount(app)                     # before any catch-all  app.mount("/", ...)
    # then in the page:  <script type="module" src="/govbot/widget.js"></script>   (or load it from your own JS)
"""
from pathlib import Path

WEB_DIR = Path(__file__).parent / "web"


def mount(app, path: str = "/govbot") -> None:
    """Serve the widget under `path`. Files are always revalidated, so a package upgrade shows up immediately."""
    from starlette.staticfiles import StaticFiles

    class NoCacheStatic(StaticFiles):
        async def get_response(self, p, scope):
            resp = await super().get_response(p, scope)
            resp.headers["Cache-Control"] = "no-cache"
            return resp

    app.mount(path, NoCacheStatic(directory=str(WEB_DIR)), name="govbot-widget")


def script_tag(path: str = "/govbot") -> str:
    return f'<script type="module" src="{path}/widget.js"></script>'


class GovBotError(Exception):
    """The gateway refused or could not be reached. `status` is the HTTP status (0 = network), `code` the gateway's error code."""

    def __init__(self, status: int, code: str, message: str = ""):
        super().__init__(f"{status} {code} {message}".strip())
        self.status, self.code = status, code


def fetch_token(gateway_url: str, secret_key: str, user_ref: str, timeout: float = 10.0) -> dict:
    """Host BACKEND -> gateway: exchange the secret key for a short-lived token for ONE signed-in user.

    Call it from an endpoint that requires your own login, and return only the token to the browser:

        @app.get("/api/govbot/token")
        def govbot_token(user=Depends(current_user)):
            return fetch_token(GATEWAY_URL, SECRET_KEY, str(user.id))

    Returns {"token", "expiresIn", "expiresAt"}. Never send `secret_key` to the browser.
    """
    import json
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        gateway_url.rstrip("/") + "/v1/token", data=json.dumps({"userRef": user_ref}).encode(), method="POST",
        headers={"Authorization": f"Bearer {secret_key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 (the URL comes from the host's own config)
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read()).get("error", {})
        except Exception:
            err = {}
        raise GovBotError(e.code, err.get("code", "http_error"), err.get("message", "")) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise GovBotError(0, "network", str(e)) from None
