import io
from datetime import timedelta

import httpx
import pytest
from conftest import SAMPLE_REPLY, FakeClient, jpeg_with_gps, make_settings
from fastapi.testclient import TestClient
from PIL import Image

from placeprobe.analyzer import AnalysisError, analyze_image, extract_json
from placeprobe.app import create_app
from placeprobe.db import Analysis
from placeprobe.storage import InvalidImageError, sanitize_image
from placeprobe.websearch import find_web_matches

# --- storage --------------------------------------------------------------------


def test_sanitize_strips_exif_and_gps():
    raw = jpeg_with_gps()
    assert Image.open(io.BytesIO(raw)).getexif()  # fixture really has EXIF
    clean, w, h = sanitize_image(raw, max_side=2048)
    img = Image.open(io.BytesIO(clean))
    assert (w, h) == (64, 48)
    assert len(img.getexif()) == 0
    assert "exif" not in img.info
    assert b"TestCam" not in clean


def test_sanitize_downscales_and_rejects_garbage():
    big = Image.new("RGB", (4000, 1000))
    buf = io.BytesIO()
    big.save(buf, format="PNG")
    _, w, h = sanitize_image(buf.getvalue(), max_side=1000)
    assert max(w, h) == 1000
    with pytest.raises(InvalidImageError):
        sanitize_image(b"not an image", max_side=1000)


@pytest.mark.parametrize(
    ("mode", "file_format"), [("I;16", "PNG"), ("I;16B", "TIFF"), ("I", "TIFF")]
)
def test_sanitize_scales_grayscale_samples(mode, file_format):
    source = io.BytesIO()
    Image.new(mode, (4, 4), 30_000).save(source, format=file_format)

    clean, width, height = sanitize_image(source.getvalue(), max_side=2048)

    assert (width, height) == (4, 4)
    with Image.open(io.BytesIO(clean)) as image:
        assert 105 <= image.convert("L").getpixel((0, 0)) <= 130


def test_sanitize_scales_samples_above_16_bits():
    source = io.BytesIO()
    image = Image.new("I", (16, 8), 2**29)
    image.paste(2**30 - 1, (8, 0, 16, 8))
    image.save(source, format="TIFF")

    clean, _, _ = sanitize_image(source.getvalue(), max_side=2048)

    with Image.open(io.BytesIO(clean)) as result:
        levels = result.convert("L")
        assert 115 <= levels.getpixel((2, 4)) <= 140
        assert levels.getpixel((12, 4)) >= 245


# --- analyzer -------------------------------------------------------------------


def test_analyzer_normalises_model_output(settings):
    fake = FakeClient()
    result = analyze_image(b"\xff\xd8fake", settings, hint="holiday 2019", client=fake)
    assert result.locations[0].name == "Westminster, London"
    assert result.locations[1].confidence == 1.0  # 120 -> percent -> clamped
    assert result.locations[1].lat is None
    assert result.web_matches == []  # model-invented sources are dropped
    call = fake.calls[0]
    assert call["model"] == "gpt-4o"
    text = call["messages"][0]["content"][0]["text"]
    assert "holiday 2019" in text
    assert call["messages"][0]["content"][1]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )


def test_extract_json_handles_fences_and_noise():
    assert extract_json('```json\n{"summary": "x"}\n```') == {"summary": "x"}
    assert extract_json('Sure! {"summary": "y"} hope that helps') == {"summary": "y"}
    with pytest.raises(AnalysisError):
        extract_json("no json here")


def test_retries_without_response_format_on_400(settings):
    class BadRequest(Exception):
        status_code = 400

    fake = FakeClient()
    calls = []
    original = fake.chat.completions.create

    def create(**kwargs):
        calls.append(kwargs)
        if "response_format" in kwargs:
            raise BadRequest("response_format not supported")
        return original(**kwargs)

    fake.chat.completions.create = create
    result = analyze_image(b"x", settings, client=fake)
    assert result.summary
    assert len(calls) == 2


# --- web UI and API ---------------------------------------------------------------


def upload(client, data=None, hint=None):
    files = {"image": ("photo.jpg", data or jpeg_with_gps(), "image/jpeg")}
    return client.post("/api/analyses", files=files, data={"hint": hint} if hint else None)


def test_api_analyses_pagination(client):
    ids = []
    for hint in ("oldest", "middle", "newest"):
        response = upload(client, hint=hint)
        assert response.status_code == 201
        ids.append(response.json()["id"])

    response = client.get("/api/analyses", params={"limit": 1, "offset": 1})
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [ids[1]]

    response = client.get("/api/analyses", params={"limit": 1, "offset": -1})
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [ids[2]]

    response = client.get("/api/analyses", params={"offset": 2**63})
    assert response.status_code == 200
    assert response.json() == []


def test_api_roundtrip(client, settings):
    r = upload(client, hint="near a river")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "completed"
    assert body["result"]["locations"][0]["country"] == "United Kingdom"
    assert body["hint"] == "near a river"

    stored = (settings.images_dir / f"{body['id']}.jpg").read_bytes()
    assert b"TestCam" not in stored

    assert client.get(f"/api/analyses/{body['id']}").json()["id"] == body["id"]
    assert len(client.get("/api/analyses").json()) == 1
    assert client.get(f"/images/{body['id']}.jpg").status_code == 200

    page = client.get(f"/a/{body['id']}")
    assert page.status_code == 200
    assert "Westminster, London" in page.text
    assert "model guesses" in page.text

    assert client.delete(f"/api/analyses/{body['id']}").status_code == 204
    assert client.get(f"/api/analyses/{body['id']}").status_code == 404
    assert not (settings.images_dir / f"{body['id']}.jpg").exists()


def test_web_form_flow(client):
    assert "Where was this photo taken?" in client.get("/").text
    files = {"image": ("photo.jpg", jpeg_with_gps(), "image/jpeg")}
    r = client.post("/analyze", files=files, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/a/")
    bad = client.post(
        "/analyze", files={"image": ("x.txt", b"hello", "text/plain")}, follow_redirects=False
    )
    assert "error=" in bad.headers["location"]


def test_analysis_downloads(client, fake_client):
    tower = {"name": "Tower", "lat": 51.5, "lng": 0, "confidence": 0.7, "reasoning": "Clock"}
    fake_client.chat.completions.reply = {**SAMPLE_REPLY, "landmarks": [tower]}
    analysis = upload(client).json()
    page = f"/a/{analysis['id']}"
    html = client.get(page).text
    for kind in ("json", "geojson"):
        assert f'href="{page}/download/{kind}"' in html
        response = client.get(f"{page}/download/{kind}")
        assert response.status_code == 200
        assert response.headers["content-disposition"] == (
            f'attachment; filename="analysis-{analysis["id"]}.{kind}"'
        )
        if kind == "json":
            assert response.json() == analysis
        else:
            assert response.headers["content-type"] == "application/geo+json"
            collection = response.json()
            assert collection["type"] == "FeatureCollection"
            location, landmark = collection["features"]
            assert location["geometry"] == {"type": "Point", "coordinates": [-0.1246, 51.5007]}
            assert landmark == {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [0, 51.5]},
                "properties": {"name": "Tower", "confidence": 0.7, "reasoning": "Clock"},
            }


def test_geojson_without_coordinates(client, fake_client):
    fake_client.chat.completions.reply = {**SAMPLE_REPLY, "locations": []}
    analysis_id = upload(client).json()["id"]
    assert client.get(f"/a/{analysis_id}/download/geojson").json() == {
        "type": "FeatureCollection",
        "features": [],
    }
    assert client.get("/a/missing/download/geojson").status_code == 404


def test_invalid_upload_rejected(client):
    assert upload(client, data=b"definitely not an image").status_code == 400


def test_model_failure_is_recorded(tmp_path):
    settings = make_settings(tmp_path)
    app = create_app(settings, client=FakeClient(reply="I cannot help with that."))
    with TestClient(app) as c:
        r = upload(c)
    assert r.status_code == 502
    assert r.json()["status"] == "failed"
    assert "JSON" in r.json()["error"]


def test_cross_origin_post_blocked(client):
    r = client.post(
        "/api/analyses",
        files={"image": ("p.jpg", jpeg_with_gps(), "image/jpeg")},
        headers={"origin": "https://evil.example"},
    )
    assert r.status_code == 403


def test_token_auth(tmp_path):
    settings = make_settings(tmp_path, PLACEPROBE_API_TOKEN="s3cret")
    app = create_app(settings, client=FakeClient())
    with TestClient(app) as c:
        assert upload(c).status_code == 401
        assert c.get("/", follow_redirects=False).headers["location"] == "/login"
        for kind in ("json", "geojson"):
            response = c.get(f"/a/example/download/{kind}", follow_redirects=False)
            assert response.headers["location"] == "/login"
        c.headers["Authorization"] = "Bearer s3cret"
        assert upload(c).status_code == 201
        del c.headers["Authorization"]
        assert c.post("/login", data={"token": "wrong"}).status_code == 401
        c.post("/login", data={"token": "s3cret"})
        assert c.get("/").status_code == 200


def test_zero_retention_deletes_image_immediately(tmp_path):
    settings = make_settings(tmp_path, PLACEPROBE_RETENTION_HOURS=0)
    app = create_app(settings, client=FakeClient())
    with TestClient(app) as c:
        body = upload(c).json()
        assert body["image_available"] is False
        assert list(settings.images_dir.iterdir()) == []
        assert body["result"]["summary"]


def test_purge_expired(tmp_path):
    settings = make_settings(tmp_path, PLACEPROBE_RETENTION_HOURS=1)
    app = create_app(settings, client=FakeClient())
    service = app.state.service
    analysis = service.analyze(jpeg_with_gps())
    with service.db.session() as s:
        row = s.get(Analysis, analysis.id)
        row.created_at = row.created_at - timedelta(hours=2)
        s.commit()
    assert service.purge_expired() == 1
    assert not service.db.get(analysis.id).has_image
    assert service.db.get(analysis.id).result["summary"] == SAMPLE_REPLY["summary"]


def test_web_search_disabled_by_default(settings):
    assert find_web_matches("0" * 32, settings) == []


def test_web_search_parses_serpapi(tmp_path):
    settings = make_settings(
        tmp_path, SERPAPI_API_KEY="k", PLACEPROBE_PUBLIC_BASE_URL="https://pp.example"
    )
    seen = {}

    def handler(request):
        seen["url"] = request.url.params["url"]
        return httpx.Response(
            200,
            json={
                "visual_matches": [
                    {"title": "Big Ben", "link": "https://a.example/1", "source": "a.example"},
                    {"title": "no link"},
                ]
            },
        )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    matches = find_web_matches("ab" * 16, settings, client=http)
    assert seen["url"] == f"https://pp.example/images/{'ab' * 16}.jpg"
    assert [m.url for m in matches] == ["https://a.example/1"]


def test_web_search_logs_provider_error_with_request_data_redacted(tmp_path, caplog):
    key = "fixture-private-key"
    base = "https://pp.example"
    image_id = "ab" * 16
    image_url = f"{base}/images/{image_id}.jpg"
    settings = make_settings(tmp_path, SERPAPI_API_KEY=key, PLACEPROBE_PUBLIC_BASE_URL=base)

    def handler(request):
        return httpx.Response(200, json={"error": f"Invalid API key. Request: {request.url}"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        assert find_web_matches(image_id, settings, client=http) == []

    assert "Reverse image search returned an error: Invalid API key." in caplog.text
    assert key not in caplog.text
    assert image_url not in caplog.text
    assert image_id not in caplog.text


def test_upload_limit(client, settings):
    settings.max_upload_mb = 0.5
    page = client.get("/")
    assert 'data-max-bytes="524288"' in page.text
    assert "up to 0.5 MB" in page.text
    response = upload(client, b"x" * 524289)
    assert response.status_code == 413
    assert "0.5 MB" in response.json()["detail"]
