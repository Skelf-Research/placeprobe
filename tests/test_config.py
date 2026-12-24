import pytest
from conftest import make_settings
from pydantic import ValidationError


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PLACEPROBE_MAX_IMAGE_SIDE", 0),
        ("PLACEPROBE_MAX_IMAGE_SIDE", -1),
        ("PLACEPROBE_MAX_UPLOAD_MB", 0),
        ("PLACEPROBE_MAX_UPLOAD_MB", -1),
        ("PLACEPROBE_REQUEST_TIMEOUT", 0),
        ("PLACEPROBE_REQUEST_TIMEOUT", -1),
        ("PLACEPROBE_RETENTION_HOURS", -1),
    ],
)
def test_rejects_out_of_range_settings(tmp_path, name, value):
    with pytest.raises(ValidationError, match=name):
        make_settings(tmp_path, **{name: value})


def test_zero_retention_is_valid(tmp_path):
    assert make_settings(tmp_path, PLACEPROBE_RETENTION_HOURS=0).retention_hours == 0
