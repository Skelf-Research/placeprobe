"""FastAPI app: a small web UI plus a JSON API."""

from __future__ import annotations

import secrets
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import __version__
from .analyzer import ChatClient
from .config import Settings, get_settings
from .service import Service
from .storage import InvalidImageError

HERE = Path(__file__).parent
COOKIE = "placeprobe_token"


class NeedsLogin(Exception):
    pass


def create_app(
    settings: Settings | None = None,
    client: ChatClient | None = None,
    http_client: httpx.Client | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    service = Service(settings, client=client, http_client=http_client)
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.globals["version"] = __version__
    templates.env.globals["auth_enabled"] = bool(settings.api_token)

    app = FastAPI(
        title="placeprobe",
        version=__version__,
        description=(
            "Ask a vision model where a photo was likely taken. Results are model "
            "guesses and can be wrong. If PLACEPROBE_API_TOKEN is set, send it as "
            "`Authorization: Bearer <token>`."
        ),
        license_info={"name": "MIT"},
    )
    app.state.service = service
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.state.settings = settings

    # --- auth and request checks -------------------------------------------------

    def token_ok(request: Request) -> bool:
        if not settings.api_token:
            return True
        supplied = request.cookies.get(COOKIE) or ""
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            supplied = header[7:].strip()
        return secrets.compare_digest(supplied.encode(), settings.api_token.encode())

    def require_api(request: Request) -> None:
        if not token_ok(request):
            raise HTTPException(status_code=401, detail="Missing or invalid token")

    def require_ui(request: Request) -> None:
        if not token_ok(request):
            raise NeedsLogin()

    @app.exception_handler(NeedsLogin)
    async def _login_redirect(request: Request, exc: NeedsLogin) -> Response:
        return RedirectResponse("/login", status_code=303)

    @app.middleware("http")
    async def same_origin_posts(request: Request, call_next):
        # Block cross-site form posts (CSRF) when the browser tells us the origin.
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = request.headers.get("origin")
            if origin and origin != "null":
                if urlsplit(origin).netloc != request.headers.get("host"):
                    return JSONResponse({"detail": "Cross-origin request blocked"}, 403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    def read_upload(image: UploadFile) -> bytes:
        limit = int(settings.max_upload_mb * 1024 * 1024)
        data = image.file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, f"Image is larger than {settings.max_upload_mb:g} MB")
        return data

    # --- web UI ------------------------------------------------------------------

    @app.get("/login", response_class=HTMLResponse, include_in_schema=False)
    def login_page(request: Request):
        if not settings.api_token:
            return RedirectResponse("/", status_code=303)
        return templates.TemplateResponse(request, "login.html", {"error": None})

    @app.post("/login", include_in_schema=False)
    def login(request: Request, token: str = Form(...)):
        if not settings.api_token or not secrets.compare_digest(
            token.encode(), settings.api_token.encode()
        ):
            return templates.TemplateResponse(
                request, "login.html", {"error": "Wrong token"}, status_code=401
            )
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie(
            COOKIE,
            token,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )
        return resp

    @app.post("/logout", include_in_schema=False)
    def logout():
        resp = RedirectResponse("/login", status_code=303)
        resp.delete_cookie(COOKIE)
        return resp

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index(request: Request, _: None = Depends(require_ui)):
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "analyses": service.db.recent(),
                "settings": settings,
                "model_configured": bool(settings.openai_api_key or settings.openai_base_url),
                "error": request.query_params.get("error"),
            },
        )

    @app.post("/analyze", include_in_schema=False)
    def analyze_form(
        image: UploadFile = File(...),
        hint: str = Form(""),
        _: None = Depends(require_ui),
    ):
        try:
            data = read_upload(image)
            analysis = service.analyze(data, hint)
        except InvalidImageError as exc:
            return RedirectResponse(f"/?error={quote(str(exc))}", status_code=303)
        except HTTPException as exc:
            return RedirectResponse(f"/?error={quote(str(exc.detail))}", status_code=303)
        return RedirectResponse(f"/a/{analysis.id}", status_code=303)

    @app.get("/a/{analysis_id}", response_class=HTMLResponse, include_in_schema=False)
    def result_page(request: Request, analysis_id: str, _: None = Depends(require_ui)):
        analysis = service.db.get(analysis_id)
        if analysis is None:
            raise HTTPException(404, "Not found")
        result = analysis.result or {}
        points = [
            {"name": p["name"], "lat": p["lat"], "lng": p["lng"], "confidence": p["confidence"]}
            for p in result.get("locations", []) + result.get("landmarks", [])
            if p.get("lat") is not None and p.get("lng") is not None
        ]
        return templates.TemplateResponse(
            request, "result.html", {"a": analysis, "r": result, "points": points}
        )

    @app.get("/a/{analysis_id}/download/{kind}", include_in_schema=False)
    def download(analysis_id: str, kind: str, _: None = Depends(require_ui)):
        analysis = service.db.get(analysis_id)
        if analysis is None or kind not in ("json", "geojson"):
            raise HTTPException(404, "Not found")
        data = analysis.to_dict()
        media_type = "application/json"
        if kind == "geojson":
            result = data["result"] or {}
            features = [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [p["lng"], p["lat"]]},
                    "properties": {key: p.get(key) for key in ("name", "confidence", "reasoning")},
                }
                for p in result.get("locations", []) + result.get("landmarks", [])
                if p.get("lat") is not None and p.get("lng") is not None
            ]
            data = {"type": "FeatureCollection", "features": features}
            media_type = "application/geo+json"
        return JSONResponse(
            data,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="analysis-{analysis.id}.{kind}"',
                "Cache-Control": "no-store",
            },
        )

    @app.post("/a/{analysis_id}/delete", include_in_schema=False)
    def delete_form(analysis_id: str, _: None = Depends(require_ui)):
        service.delete(analysis_id)
        return RedirectResponse("/", status_code=303)

    @app.get("/images/{analysis_id}.jpg", include_in_schema=False)
    def image(request: Request, analysis_id: str):
        # With reverse image search enabled the search provider must fetch this URL,
        # so the random id is the only protection. Otherwise the token is required.
        if not settings.web_search_enabled and not token_ok(request):
            raise HTTPException(401, "Missing or invalid token")
        try:
            data = service.store.read(analysis_id)
        except ValueError:
            data = None
        if data is None:
            raise HTTPException(404, "Image not found (it may have expired)")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"status": "ok", "version": __version__}

    # --- JSON API ----------------------------------------------------------------

    @app.post("/api/analyses", tags=["api"], dependencies=[Depends(require_api)])
    def api_create(image: UploadFile = File(...), hint: str | None = Form(None)):
        """Upload an image and get the model's location guess back (synchronous)."""
        data = read_upload(image)
        try:
            analysis = service.analyze(data, hint)
        except InvalidImageError as exc:
            raise HTTPException(400, str(exc)) from exc
        status = 201 if analysis.status == "completed" else 502
        return JSONResponse(analysis.to_dict(), status_code=status)

    @app.get("/api/analyses", tags=["api"], dependencies=[Depends(require_api)])
    def api_list(limit: int = 50):
        return [a.to_dict() for a in service.db.recent(max(1, min(limit, 500)))]

    @app.get("/api/analyses/{analysis_id}", tags=["api"], dependencies=[Depends(require_api)])
    def api_get(analysis_id: str):
        analysis = service.db.get(analysis_id)
        if analysis is None:
            raise HTTPException(404, "Not found")
        return analysis.to_dict()

    @app.delete(
        "/api/analyses/{analysis_id}",
        tags=["api"],
        status_code=204,
        dependencies=[Depends(require_api)],
    )
    def api_delete(analysis_id: str):
        if not service.delete(analysis_id):
            raise HTTPException(404, "Not found")
        return Response(status_code=204)

    return app
