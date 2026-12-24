import json

import pytest
from conftest import jpeg_with_gps

from placeprobe import analyzer, config
from placeprobe.cli import main


@pytest.fixture(autouse=True)
def use_offline_client(monkeypatch, settings, fake_client):
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    monkeypatch.setattr(analyzer, "make_client", lambda _: fake_client)


def test_analyze_prints_json_without_web_matches(tmp_path, capsys, fake_client):
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(jpeg_with_gps())

    assert main(["analyze", str(photo), "--hint", "near a river"]) == 0

    output = capsys.readouterr()
    result = json.loads(output.out)
    assert result["summary"]
    assert result["locations"]
    assert "web_matches" not in result
    assert not output.err
    prompt = fake_client.calls[0]["messages"][0]["content"][0]["text"]
    assert "near a river" in prompt


def test_analyze_reports_missing_file(tmp_path, capsys, fake_client):
    assert main(["analyze", str(tmp_path / "missing.jpg")]) == 1

    output = capsys.readouterr()
    assert not output.out
    assert output.err.startswith("error:")
    assert fake_client.calls == []


def test_analyze_reports_unsupported_image(tmp_path, capsys, fake_client):
    not_an_image = tmp_path / "not-an-image.txt"
    not_an_image.write_text("plain text", encoding="utf-8")

    assert main(["analyze", str(not_an_image)]) == 1

    output = capsys.readouterr()
    assert not output.out
    assert "not a supported image" in output.err
    assert fake_client.calls == []
