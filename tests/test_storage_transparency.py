"""Sanitization preserves visible pixels when removing image transparency."""

import io

import pytest
from PIL import Image

from placeprobe.storage import sanitize_image


@pytest.mark.parametrize("mode", ["P", "P-alpha", "RGBA", "LA", "RGB", "L"])
def test_transparent_images_are_composited_on_white(mode):
    if mode.startswith("P"):
        image = Image.new("P", (4, 4), 0)
        image.putpalette([0, 0, 0, 255, 0, 0] + [0] * 762)
        image.info["transparency"] = b"\x00\xff" if mode == "P-alpha" else 0
    elif mode in ("RGBA", "LA"):
        image = Image.new(mode, (4, 4), (0, 0, 0, 0) if mode == "RGBA" else (0, 0))
    else:
        image = Image.new(mode, (4, 4), 0)
        image.info["transparency"] = (0, 0, 0) if mode == "RGB" else 0
    encoded = io.BytesIO()
    image.save(encoded, format="PNG")

    cleaned, width, height = sanitize_image(encoded.getvalue(), max_side=2048)
    assert (width, height) == (4, 4)
    with Image.open(io.BytesIO(cleaned)) as result:
        assert result.mode == "RGB"
        assert min(result.getpixel((0, 0))) >= 250
        assert not result.getexif()
        assert "transparency" not in result.info


def test_opaque_palette_pixels_keep_their_color():
    image = Image.new("P", (4, 4), 1)
    image.putpalette([0, 0, 0, 255, 0, 0] + [0] * 762)
    image.info["transparency"] = 0
    encoded = io.BytesIO()
    image.save(encoded, format="PNG")
    cleaned, _, _ = sanitize_image(encoded.getvalue(), max_side=2048)
    with Image.open(io.BytesIO(cleaned)) as result:
        red, green, blue = result.getpixel((0, 0))
        assert red >= 250
        assert max(green, blue) <= 5
