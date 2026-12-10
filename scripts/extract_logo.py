"""Remove the white matte without resampling the school's original artwork."""

from pathlib import Path
from PIL import Image, ImageChops, ImageOps

ROOT = Path(__file__).resolve().parents[1]


def extract():
    source = Image.open(ROOT / "E.png").convert("RGB")
    bounds = ImageChops.difference(source, Image.new("RGB", source.size, "white")).getbbox()
    logo = source.crop(bounds).convert("RGBA")
    for y in range(logo.height):
        for x in range(logo.width):
            r, g, b, _ = logo.getpixel((x, y))
            ink = (4, 45, 100) if r <= b else (255, 117, 31)
            channel = 0 if r <= b else 2
            alpha = min(1, (255 - (r, g, b)[channel]) / (255 - ink[channel]))
            alpha = max(255 - min(r, g, b), round(255 * alpha)) / 255
            if alpha:
                rgb = tuple(min(255, max(0, round(255 - (255 - c) / alpha))) for c in (r, g, b))
                logo.putpixel((x, y), (*rgb, round(255 * alpha)))
            else:
                logo.putpixel((x, y), (0, 0, 0, 0))
    ImageOps.expand(logo, border=10, fill=(0, 0, 0, 0)).save(ROOT / "council_portal/static/school-logo.png")


if __name__ == "__main__":
    extract()
