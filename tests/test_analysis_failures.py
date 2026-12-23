"""Malformed model responses reach a terminal failed state."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from conftest import FakeClient, jpeg_with_gps, make_settings
from fastapi.testclient import TestClient

from placeprobe.analyzer import AnalysisError, analyze_image
from placeprobe.app import create_app


@pytest.mark.parametrize(
    "response",
    [
        None,
        SimpleNamespace(choices=[]),
        SimpleNamespace(choices=None),
        SimpleNamespace(choices=[None]),
        SimpleNamespace(choices=[SimpleNamespace(message=None)]),
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=None))]),
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=[]))]),
    ],
)
def test_invalid_response_is_analysis_error(response, settings):
    client = FakeClient()
    client.chat.completions.create = Mock(return_value=response)
    with pytest.raises(AnalysisError, match="Model returned"):
        analyze_image(b"synthetic", settings, client=client)


@pytest.mark.parametrize("unexpected", [False, True])
def test_failure_is_persisted_and_retention_applies(unexpected, tmp_path, monkeypatch, caplog):
    settings = make_settings(tmp_path, PLACEPROBE_RETENTION_HOURS=0)
    client = FakeClient()
    client.chat.completions.create = Mock(return_value=SimpleNamespace(choices=[]))
    if unexpected:
        monkeypatch.setattr(
            "placeprobe.service.analyze_image", Mock(side_effect=RuntimeError("synthetic failure"))
        )
    app = create_app(settings, client=client)
    with TestClient(app) as api:
        response = api.post(
            "/api/analyses", files={"image": ("test.jpg", jpeg_with_gps(), "image/jpeg")}
        )
        assert response.status_code == 502
        body = response.json()
        assert body["status"] == "failed"
        saved = api.get(f"/api/analyses/{body['id']}").json()
        assert saved["status"] == "failed"
        assert saved["error"]
        assert not saved["image_available"]
        assert app.state.service.store.read(body["id"]) is None
        assert all(row.status != "running" for row in app.state.service.db.recent())
    if unexpected:
        assert "synthetic failure" in caplog.text
        assert any(record.exc_info for record in caplog.records)
        assert "synthetic failure" not in body["error"]
