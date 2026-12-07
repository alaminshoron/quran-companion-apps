#!/usr/bin/env python3
"""
Unified Multi-Platform Icon Generator — alaminshoron.art / Al-Quran Suite
-------------------------------------------------------------------------
Takes a single high-resolution source logo (e.g. brand/logo.png) and exports
production-ready icons for every platform:
  - Web & iPad/iPhone PWA : favicon.ico, icon-192.png, icon-512.png,
                            icon-512-maskable.png, apple-touch-icon (180/167/152)
  - Android               : mipmap-{mdpi..xxxhdpi} (square & round),
                            adaptive ic_launcher_foreground.png (432px safe-zone),
                            ic_launcher_background.xml & mipmap-anydpi-v26 XMLs
  - Windows               : multi-resolution app.ico (16..256px) + tray-64.png
  - Linux                 : 128/256/512px hicolor PNGs + tray-64.png
  - macOS (MacBook)       : native Apple AppIcon.icns (16..1024px) + menu bar PNGs

Usage (Windows PowerShell / Linux / macOS):
  pip install pillow
  python generate_platform_icons.py --source brand/logo.png --out icons
"""

import argparse
import io
import struct
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageOps
except ImportError:
    print("[ERROR] Pillow is not installed. Run: pip install pillow", file=sys.stderr)
    sys.exit(1)


DEFAULT_BG_HEX = "#0a0a0c"
DEFAULT_BORDER_RGBA = (255, 255, 255, 28)

IC_LAUNCHER_BG_XML = """<?xml version="1.0" encoding="utf-8"?>
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp"
    android:height="108dp"
    android:viewportWidth="108"
    android:viewportHeight="108">
    <path
        android:fillColor="{bg_hex}"
        android:pathData="M0,0h108v108h-108z" />
</vector>
"""

IC_LAUNCHER_ADAPTIVE_XML = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@drawable/ic_launcher_background" />
    <foreground android:drawable="@drawable/ic_launcher_foreground" />
</adaptive-icon>
"""


def parse_hex_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Expected 6-digit hex color like #0a0a0c, got: {hex_color}")
    r = int(cleaned[0:2], 16)
    g = int(cleaned[2:4], 16)
    b = int(cleaned[4:6], 16)
    return (r, g, b, alpha)


def load_trimmed_logo(source_path: Path) -> Image.Image:
    if not source_path.is_file():
        raise FileNotFoundError(f"Source logo not found: {source_path}")
    with Image.open(source_path) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGBA")
        bbox = img.getbbox()
        if bbox:
            img = img.crop(bbox)
        return img.copy()


def draw_rounded_tile(
    size: int,
    bg_rgba: tuple[int, int, int, int],
    radius_ratio: float = 0.22,
    outer_margin_ratio: float = 0.0,
    border_rgba: tuple[int, int, int, int] | None = DEFAULT_BORDER_RGBA,
    circle: bool = False,
) -> Image.Image:
    """Renders an antialiased rounded-square or circular tile via 4x supersampling."""
    ss = 4
    big = size * ss
    tile = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)

    margin = int(round(big * outer_margin_ratio))
    rect = [margin, margin, big - 1 - margin, big - 1 - margin]
    stroke_w = max(ss, int(round(big * 0.012))) if border_rgba else 0

    if circle:
        draw.ellipse(rect, fill=bg_rgba, outline=border_rgba if stroke_w else None, width=stroke_w)
    elif radius_ratio <= 0.0:
        draw.rectangle(rect, fill=bg_rgba)
    else:
        radius = int(round((big - 2 * margin) * radius_ratio))
        draw.rounded_rectangle(
            rect,
            radius=radius,
            fill=bg_rgba,
            outline=border_rgba if stroke_w else None,
            width=stroke_w,
        )

    return tile.resize((size, size), Image.Resampling.LANCZOS)


def render_icon(
    logo: Image.Image,
    size: int,
    padding_ratio: float,
    bg_rgba: tuple[int, int, int, int] | None = None,
    radius_ratio: float = 0.0,
    outer_margin_ratio: float = 0.0,
    border_rgba: tuple[int, int, int, int] | None = None,
    circle: bool = False,
) -> Image.Image:
    if bg_rgba is None:
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    else:
        canvas = draw_rounded_tile(
            size=size,
            bg_rgba=bg_rgba,
            radius_ratio=radius_ratio,
            outer_margin_ratio=outer_margin_ratio,
            border_rgba=border_rgba,
            circle=circle,
        )

    inner = max(1, int(round(size * (1.0 - 2.0 * padding_ratio))))
    fitted = ImageOps.contain(logo, (inner, inner), Image.Resampling.LANCZOS)
    ox = (size - fitted.width) // 2
    oy = (size - fitted.height) // 2
    canvas.alpha_composite(fitted, (ox, oy))
    return canvas


def build_icns_bytes(logo: Image.Image, bg_rgba: tuple[int, int, int, int]) -> bytes:
    """
    Constructs a valid Apple .icns file with PNG-compressed icons up to 1024x1024
    following macOS squircle spacing (~9% outer margin) — works on Windows/Linux too.
    """
    specs = [
        (b"icp4", 16),
        (b"icp5", 32),
        (b"icp6", 64),
        (b"ic07", 128),
        (b"ic08", 256),
        (b"ic09", 512),
        (b"ic10", 1024),
    ]
    chunks: list[bytes] = []
    for ostype, px in specs:
        img = render_icon(
            logo=logo,
            size=px,
            padding_ratio=0.22,
            bg_rgba=bg_rgba,
            radius_ratio=0.225,
            outer_margin_ratio=0.085,
            border_rgba=DEFAULT_BORDER_RGBA if px >= 64 else None,
        )
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        png_bytes = buf.getvalue()
        chunks.append(ostype + struct.pack(">I", len(png_bytes) + 8) + png_bytes)

    body = b"".join(chunks)
    return b"icns" + struct.pack(">I", len(body) + 8) + body


def save_png(img: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, format="PNG", optimize=True)


def generate_all(source: Path, out_dir: Path, bg_hex: str) -> None:
    bg_rgba = parse_hex_rgba(bg_hex, 255)
    logo = load_trimmed_logo(source)
    out_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # 1. WEB & iPAD / iPHONE (PWA)
    # ------------------------------------------------------------------
    web_dir = out_dir / "web"
    web_dir.mkdir(parents=True, exist_ok=True)

    # Standard rounded web icons
    for px in (192, 512):
        icon = render_icon(logo, px, padding_ratio=0.16, bg_rgba=bg_rgba, radius_ratio=0.22, border_rgba=DEFAULT_BORDER_RGBA)
        save_png(icon, web_dir / f"icon-{px}.png")

    # Maskable PWA icon (full opaque square + generous 22% safe-zone padding)
    maskable = render_icon(logo, 512, padding_ratio=0.22, bg_rgba=bg_rgba, radius_ratio=0.0)
    save_png(maskable, web_dir / "icon-512-maskable.png")

    # Apple Touch Icons (iPhone 180, iPad Pro 167, iPad 152 — MUST be opaque squares; iOS rounds them)
    for px in (180, 167, 152):
        apple_icon = render_icon(logo, px, padding_ratio=0.17, bg_rgba=bg_rgba, radius_ratio=0.0)
        save_png(apple_icon, web_dir / f"apple-touch-icon-{px}.png")

    # Multi-size favicon.ico
    fav_base = render_icon(logo, 256, padding_ratio=0.14, bg_rgba=bg_rgba, radius_ratio=0.22, border_rgba=DEFAULT_BORDER_RGBA)
    fav_base.save(web_dir / "favicon.ico", format="ICO", sizes=[(16, 16), (32, 32), (48, 48)])

    # ------------------------------------------------------------------
    # 2. ANDROID (LEGACY MIPMAPS + ADAPTIVE SAFE-ZONE FOREGROUND)
    # ------------------------------------------------------------------
    android_dir = out_dir / "android"
    densities = [
        ("mipmap-mdpi", 48),
        ("mipmap-hdpi", 72),
        ("mipmap-xhdpi", 96),
        ("mipmap-xxhdpi", 144),
        ("mipmap-xxxhdpi", 192),
    ]
    for folder, px in densities:
        sq = render_icon(logo, px, padding_ratio=0.16, bg_rgba=bg_rgba, radius_ratio=0.20, border_rgba=DEFAULT_BORDER_RGBA if px >= 72 else None)
        rnd = render_icon(logo, px, padding_ratio=0.18, bg_rgba=bg_rgba, circle=True, border_rgba=DEFAULT_BORDER_RGBA if px >= 72 else None)
        save_png(sq, android_dir / folder / "ic_launcher.png")
        save_png(rnd, android_dir / folder / "ic_launcher_round.png")

    # Adaptive Icon Foreground (432x432 transparent canvas, 24% padding so edges never clip in circle/squircle masks)
    adaptive_fg = render_icon(logo, 432, padding_ratio=0.24, bg_rgba=None)
    save_png(adaptive_fg, android_dir / "drawable-xxxhdpi" / "ic_launcher_foreground.png")

    (android_dir / "drawable").mkdir(parents=True, exist_ok=True)
    (android_dir / "drawable" / "ic_launcher_background.xml").write_text(
        IC_LAUNCHER_BG_XML.format(bg_hex=bg_hex), encoding="utf-8"
    )
    anydpi_dir = android_dir / "mipmap-anydpi-v26"
    anydpi_dir.mkdir(parents=True, exist_ok=True)
    (anydpi_dir / "ic_launcher.xml").write_text(IC_LAUNCHER_ADAPTIVE_XML, encoding="utf-8")
    (anydpi_dir / "ic_launcher_round.xml").write_text(IC_LAUNCHER_ADAPTIVE_XML, encoding="utf-8")

    # ------------------------------------------------------------------
    # 3. WINDOWS (MULTI-RESOLUTION .ICO + TRAY PNG)
    # ------------------------------------------------------------------
    win_dir = out_dir / "windows"
    win_dir.mkdir(parents=True, exist_ok=True)
    win_base = render_icon(logo, 256, padding_ratio=0.15, bg_rgba=bg_rgba, radius_ratio=0.22, border_rgba=DEFAULT_BORDER_RGBA)
    win_base.save(
        win_dir / "app.ico",
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    save_png(render_icon(logo, 64, padding_ratio=0.15, bg_rgba=bg_rgba, radius_ratio=0.22), win_dir / "tray-64.png")

    # ------------------------------------------------------------------
    # 4. LINUX (HICOLOR PNGS + TRAY PNG)
    # ------------------------------------------------------------------
    linux_dir = out_dir / "linux"
    linux_dir.mkdir(parents=True, exist_ok=True)
    for px in (128, 256, 512):
        l_icon = render_icon(logo, px, padding_ratio=0.15, bg_rgba=bg_rgba, radius_ratio=0.22, border_rgba=DEFAULT_BORDER_RGBA)
        save_png(l_icon, linux_dir / f"quran-azan-{px}.png")
    save_png(render_icon(logo, 64, padding_ratio=0.15, bg_rgba=bg_rgba, radius_ratio=0.22), linux_dir / "quran-azan-tray.png")

    # ------------------------------------------------------------------
    # 5. MACOS / MACBOOK (.ICNS + MENU BAR ICONS)
    # ------------------------------------------------------------------
    mac_dir = out_dir / "macos"
    mac_dir.mkdir(parents=True, exist_ok=True)
    (mac_dir / "AppIcon.icns").write_bytes(build_icns_bytes(logo, bg_rgba))
    save_png(render_icon(logo, 22, padding_ratio=0.10, bg_rgba=None), mac_dir / "menubar-22.png")
    save_png(render_icon(logo, 44, padding_ratio=0.10, bg_rgba=None), mac_dir / "menubar-44.png")

    print(f"[OK] Unified icons generated from: {source.resolve()}")
    print(f"     Output root : {out_dir.resolve()}")
    print("     Platforms   :")
    print("       - icons/web/      (favicon.ico, icon-192/512, maskable, apple-touch-icon 180/167/152)")
    print("       - icons/android/  (mipmap-mdpi..xxxhdpi, adaptive foreground + XMLs)")
    print("       - icons/windows/  (app.ico [16..256px], tray-64.png)")
    print("       - icons/linux/    (quran-azan-128/256/512.png, tray-64.png)")
    print("       - icons/macos/    (AppIcon.icns [16..1024px], menubar-22/44.png)")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate unified platform icons from a single high-res logo."
    )
    parser.add_argument("--source", required=True, help="Path to master logo PNG (e.g. brand/logo.png)")
    parser.add_argument("--out", default="icons", help="Output folder (default: ./icons)")
    parser.add_argument("--bg", default=DEFAULT_BG_HEX, help="Tile background hex color (default: #0a0a0c)")
    args = parser.parse_args()

    try:
        generate_all(Path(args.source), Path(args.out), args.bg)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()