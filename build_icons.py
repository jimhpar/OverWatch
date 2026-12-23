"""Build app_icon.ico from app_logo.png. Run again whenever the logo changes."""

import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(ROOT, "app_logo.png")
TARGET = os.path.join(ROOT, "app_icon.ico")
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def render(logo, size):
    """Crop closer to the artwork (tighter for small sizes) on a white rounded tile."""
    margin = 0.155 if size <= 48 else 0.11
    inset = round(logo.width * margin)
    art = logo.crop((inset, inset, logo.width - inset, logo.height - inset))

    mask = Image.new("L", art.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, art.width - 1, art.height - 1), radius=round(art.width * 0.2), fill=255
    )
    tile = Image.new("RGBA", art.size, (255, 255, 255, 255))
    tile.alpha_composite(art)
    tile.putalpha(mask)
    return tile.resize((size, size), Image.Resampling.LANCZOS)


def main():
    logo = Image.open(SOURCE).convert("RGBA")
    images = [render(logo, size) for size in SIZES]
    images[-1].save(
        TARGET, format="ICO", sizes=[(s, s) for s in SIZES], append_images=images[:-1]
    )
    print(f"Created {TARGET}")


if __name__ == "__main__":
    main()
