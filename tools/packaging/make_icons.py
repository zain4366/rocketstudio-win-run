"""Draw the placeholder app icon (T2): accent rounded square with a white rocket silhouette.
Original artwork made by this script (no third-party assets). The real icon comes with the
product name at G1. Usage: python tools/packaging/make_icons.py  (needs Pillow; writes
app/src-tauri/icons/)."""

import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[2] / "app" / "src-tauri" / "icons"


def draw(n: int) -> Image.Image:
    s = 4 * n                       # supersample, then downscale for smooth edges
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(0.22 * s), fill=(37, 99, 235, 255))
    cx, w = s / 2, 0.16 * s
    top, body_top, body_bot = 0.14 * s, 0.34 * s, 0.70 * s
    white = (255, 255, 255, 255)
    d.polygon([(cx, top), (cx + w, body_top), (cx - w, body_top)], fill=white)          # nose
    d.rectangle([cx - w, body_top, cx + w, body_bot], fill=white)                        # body
    d.polygon([(cx - w, 0.54 * s), (cx - 2.1 * w, body_bot + 0.06 * s), (cx - w, body_bot)], fill=white)
    d.polygon([(cx + w, 0.54 * s), (cx + 2.1 * w, body_bot + 0.06 * s), (cx + w, body_bot)], fill=white)
    d.polygon([(cx - 0.6 * w, body_bot), (cx + 0.6 * w, body_bot), (cx, 0.88 * s)],
              fill=(245, 158, 11, 255))                                                  # flame
    return im.resize((n, n), Image.LANCZOS)


def icns() -> bytes:
    """The Mac's icon file (T32a): a header and one PNG per size, as macOS 10.7 and later read it. Written here because Pillow's own writer differs between its versions."""
    parts = b""
    for kind, n in ((b"icp4", 16), (b"icp5", 32), (b"ic07", 128), (b"ic08", 256), (b"ic09", 512), (b"ic10", 1024), (b"ic11", 32), (b"ic12", 64), (b"ic13", 256), (b"ic14", 512)):
        buf = io.BytesIO()
        draw(n).save(buf, "PNG")
        parts += kind + struct.pack(">I", 8 + buf.tell()) + buf.getvalue()
    return b"icns" + struct.pack(">I", 8 + len(parts)) + parts


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    big = draw(512)
    big.save(OUT / "icon.png")
    draw(32).save(OUT / "32x32.png")
    draw(128).save(OUT / "128x128.png")
    draw(256).save(OUT / "128x128@2x.png")
    big.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    (OUT / "icon.icns").write_bytes(icns())
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
