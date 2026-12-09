"""Build monochrome photo receipts with the booth artwork and date."""

import datetime
import pathlib

from PIL import Image
from PIL import ImageDraw
from PIL import ImageEnhance
from PIL import ImageFont
from PIL import ImageOps

import settings

PRINT_WIDTH = 576
FONT = settings.ROOT / "static/fonts/DepartureMono-Regular.otf"
_DATE_PADDING = 5


def resize_strip(image: Image.Image) -> Image.Image:
    """Resize an image to the print width while preserving its proportions."""
    height = max(1, image.height * PRINT_WIDTH // image.width)
    return image.resize((PRINT_WIDTH, height), Image.Resampling.LANCZOS)


def date_strip() -> Image.Image:
    """Render the local date centered on a white strip."""
    text = datetime.date.today().strftime("%d-%m-%Y")
    font = ImageFont.truetype(str(FONT), 30)
    left, top, right, bottom = font.getbbox(text)
    text_width = right - left
    height = bottom - top + 2 * _DATE_PADDING

    strip = Image.new("1", (PRINT_WIDTH, height), 1)
    x = (PRINT_WIDTH - text_width) // 2 - left
    y = _DATE_PADDING - top
    ImageDraw.Draw(strip).text((x, y), text, font=font, fill=0)
    return strip


def _load_grayscale_strip(path: str | pathlib.Path) -> Image.Image:
    """Load and resize artwork before converting it to grayscale."""
    with Image.open(path) as source:
        return ImageOps.grayscale(resize_strip(source.convert("RGB")))


def convert_image(
    input_path: str | pathlib.Path,
    output_path: str | pathlib.Path = settings.ROOT / "preview.png",
) -> None:
    """Save a one-bit receipt with the photo, booth logo, and local date.

    Args:
        input_path: Path to the source photo.
        output_path: Destination for the assembled receipt image.
    """
    photo = _load_grayscale_strip(input_path)
    photo = ImageEnhance.Brightness(photo).enhance(1.3)
    photo = ImageEnhance.Contrast(photo).enhance(0.7)
    logo = _load_grayscale_strip(settings.ROOT / "logo.png")

    strips = (
        photo.convert("1", dither=Image.Dither.FLOYDSTEINBERG),
        logo.convert("1", dither=Image.Dither.NONE),
        date_strip(),
    )
    height = sum(strip.height for strip in strips)
    receipt = Image.new("1", (PRINT_WIDTH, height), 1)
    offset = 0
    for strip in strips:
        receipt.paste(strip, (0, offset))
        offset += strip.height
    receipt.save(output_path)


if __name__ == "__main__":
    convert_image(settings.ROOT / "photo.jpg")
