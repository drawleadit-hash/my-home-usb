"""
Serves the built web app from the backend, so one command runs everything on one
port. Used on a test computer. On a real server nginx does this (see deploy/saas/).
"""
import os

from starlette.responses import FileResponse, Response
from starlette.staticfiles import StaticFiles

# Pages need the location (check-in) and the Razorpay payment window. The API keeps
# the stricter SECURITY_HEADERS.
PAGE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=(self), microphone=(), camera=()",
}


class WebPages(StaticFiles):
    """Real files as they are; every other address gets index.html, because the
    pages are chosen inside the browser."""

    async def get_response(self, path: str, scope) -> Response:
        if scope["method"] not in ("GET", "HEAD"):
            return Response(status_code=405, headers={"Allow": "GET, HEAD", **PAGE_HEADERS})
        full, found = self.lookup_path(path)
        if found and os.path.isfile(full) and not path.endswith("index.html"):
            response = await super().get_response(path, scope)
            cached = "public, max-age=31536000, immutable" if path.replace("\\", "/").startswith("static/") else "no-cache"
            response.headers["Cache-Control"] = cached
        else:
            if scope["path"].startswith("/api"):
                return Response('{"detail":"Not Found"}', status_code=404, media_type="application/json")
            # A stale chunk URL must be a real 404, not an HTML page returned as
            # JavaScript with status 200. Keep client-side page routes working.
            if path != "index.html" and (path.replace("\\", "/").startswith("static/") or os.path.splitext(path)[1]):
                return Response(status_code=404, headers=PAGE_HEADERS)
            response = FileResponse(os.path.join(self.directory, "index.html"), headers={"Cache-Control": "no-cache"})
        response.headers.update(PAGE_HEADERS)
        return response


def add_web_pages(app, folder: str):
    app.mount("/", WebPages(directory=folder), name="web")
