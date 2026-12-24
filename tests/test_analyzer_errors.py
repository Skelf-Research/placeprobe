from unittest.mock import Mock

import pytest
from conftest import FakeClient

from placeprobe.analyzer import AnalysisError, analyze_image, extract_json


def test_server_error_does_not_retry(settings):
    class ServerError(Exception):
        status_code = 500

    fake = FakeClient(ServerError("provider unavailable"))

    with pytest.raises(AnalysisError, match="provider unavailable"):
        analyze_image(b"x", settings, client=fake)

    assert len(fake.calls) == 1


def test_failed_retry_reports_the_second_error(settings):
    class BadRequest(Exception):
        status_code = 400

    fake = FakeClient()
    create = Mock(
        side_effect=[BadRequest("response format unsupported"), TimeoutError("retry timed out")]
    )
    fake.chat.completions.create = create

    with pytest.raises(AnalysisError, match="retry timed out"):
        analyze_image(b"x", settings, client=fake)

    assert create.call_count == 2
    first, second = create.call_args_list
    assert first.kwargs["response_format"] == {"type": "json_object"}
    assert "response_format" not in second.kwargs


def test_extract_json_rejects_non_object_values():
    with pytest.raises(AnalysisError, match="Model reply was not a JSON object"):
        extract_json("[1, 2]")
