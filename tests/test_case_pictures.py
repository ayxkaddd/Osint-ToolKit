"""Case pictures and note images: checked before they are decoded, turned the right way."""
import io
import struct
import zlib

import pytest

from conftest import png
from services.investigations import images


def _empty_png(width, height) -> bytes:
    """Only says how large it is: decoding it would fail, so nothing may try."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 1, 0, 0, 0, 0))
            + chunk(b"IDAT", b"") + chunk(b"IEND", b""))


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
@pytest.mark.parametrize("process", [images.process_picture, images.process_note_image])
@pytest.mark.parametrize("side", [8000, 20_000])     # over our limit; over Pillow's own too
def test_huge_dimensions_are_refused_before_decoding(process, side):
    with pytest.raises(ValueError, match="50 megapixels"):
        process(_empty_png(side, side))


def test_a_huge_picture_is_an_answer_not_a_crash(client, investigation):
    response = client.put(f"/api/investigations/{investigation}", files={"picture": ("a.png", _empty_png(20_000, 20_000))})
    assert response.status_code == 400 and "megapixels" in response.json()["detail"]


@pytest.mark.parametrize("process", [images.process_picture, images.process_note_image])
def test_phone_photos_are_turned_the_right_way(process):
    from PIL import Image
    exif = Image.Exif()
    exif[0x0112] = 6        # taken upright, stored on its side
    stored = Image.open(io.BytesIO(process(png((40, 30), fmt="JPEG", exif=exif))))
    assert stored.size == (30, 40) and not stored.getexif().get(0x0112)


def test_case_picture_formats():
    assert images.process_picture(png(fmt="AVIF"))
    for data in (png(fmt="TIFF"), b"<svg/>", png()[:60]):
        with pytest.raises(ValueError, match="Only PNG"):
            images.process_picture(data)
