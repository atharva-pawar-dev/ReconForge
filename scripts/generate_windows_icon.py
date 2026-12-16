"""Generate branded multi-resolution RGBA Windows icon (`assets/reconforge.ico`) with zero external dependencies."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import List, Tuple

SIZES = (16, 32, 48, 64, 128, 256)


def _blend(dst: Tuple[int, int, int, int], src: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
    sr, sg, sb, sa = src
    if sa <= 0:
        return dst
    if sa >= 255:
        return src
    dr, dg, db, da = dst
    af = sa / 255.0
    inv = 1.0 - af
    out_a = min(255, int(sa + da * inv))
    return (
        int(sr * af + dr * inv),
        int(sg * af + dg * inv),
        int(sb * af + db * inv),
        out_a,
    )


def _render_icon_rgba(size: int) -> bytes:
    """Render crisp navy-slate tile with sky-blue accent border, comparison bars & emerald check."""
    buf = bytearray(size * size * 4)

    def put_px(x: int, y: int, rgba: Tuple[int, int, int, int]) -> None:
        if 0 <= x < size and 0 <= y < size:
            idx = (y * size + x) * 4
            cur = (buf[idx], buf[idx + 1], buf[idx + 2], buf[idx + 3])
            nr, ng, nb, na = _blend(cur, rgba)
            buf[idx : idx + 4] = bytes((nr, ng, nb, na))

    pad = max(1.0, size * 0.06)
    rad = max(2.0, size * 0.18)
    border_w = max(1.0, size * 0.06)

    navy_top = (15, 23, 42, 255)      # #0f172a
    navy_bot = (30, 41, 59, 255)      # #1e293b
    sky_border = (2, 132, 199, 255)   # #0284c7
    bar_light = (241, 245, 249, 255)  # #f1f5f9
    bar_sky = (56, 189, 248, 255)     # #38bdf8
    emerald = (16, 185, 129, 255)     # #10b981
    check_white = (255, 255, 255, 255)

    # Rounded square SDF background + border
    cx0, cx1 = pad + rad, size - pad - rad
    cy0, cy1 = pad + rad, size - pad - rad
    for y in range(size):
        t_y = y / max(1, size - 1)
        bg = (
            int(navy_top[0] * (1 - t_y) + navy_bot[0] * t_y),
            int(navy_top[1] * (1 - t_y) + navy_bot[1] * t_y),
            int(navy_top[2] * (1 - t_y) + navy_bot[2] * t_y),
            255,
        )
        for x in range(size):
            px = x + 0.5
            py = y + 0.5
            qx = max(cx0 - px, 0.0, px - cx1)
            qy = max(cy0 - py, 0.0, py - cy1)
            dist = (qx * qx + qy * qy) ** 0.5 - rad
            if dist <= 0.7:
                alpha = 255 if dist < -0.5 else max(0, min(255, int((0.7 - dist) / 1.2 * 255)))
                if dist >= -border_w:
                    put_px(x, y, (sky_border[0], sky_border[1], sky_border[2], alpha))
                else:
                    put_px(x, y, (bg[0], bg[1], bg[2], alpha))

    # Draw horizontal dataset comparison bars (left & right aligned)
    def fill_rect(rx0: float, ry0: float, rx1: float, ry1: float, rgba: Tuple[int, int, int, int]) -> None:
        for yy in range(max(0, int(ry0)), min(size, int(ry1 + 1))):
            for xx in range(max(0, int(rx0)), min(size, int(rx1 + 1))):
                put_px(xx, yy, rgba)

    fill_rect(size * 0.22, size * 0.28, size * 0.56, size * 0.37, bar_light)
    fill_rect(size * 0.22, size * 0.45, size * 0.64, size * 0.54, bar_sky)
    fill_rect(size * 0.22, size * 0.62, size * 0.48, size * 0.71, bar_light)

    # Bottom-right emerald verification badge + crisp white check mark
    bx = size * 0.70
    by = size * 0.69
    br = max(2.2, size * 0.17)
    for y in range(size):
        for x in range(size):
            dx = (x + 0.5) - bx
            dy = (y + 0.5) - by
            d = (dx * dx + dy * dy) ** 0.5 - br
            if d <= 0.7:
                a = 255 if d < -0.4 else max(0, min(255, int((0.7 - d) / 1.1 * 255)))
                put_px(x, y, (emerald[0], emerald[1], emerald[2], a))

    # Check stroke inside emerald badge
    def draw_seg(x0: float, y0: float, x1: float, y1: float, r: float) -> None:
        steps = max(12, int(size * 1.5))
        for i in range(steps + 1):
            t = i / steps
            sx = x0 + (x1 - x0) * t
            sy = y0 + (y1 - y0) * t
            for yy in range(max(0, int(sy - r - 1)), min(size, int(sy + r + 2))):
                for xx in range(max(0, int(sx - r - 1)), min(size, int(sx + r + 2))):
                    if ((xx + 0.5 - sx) ** 2 + (yy + 0.5 - sy) ** 2) ** 0.5 <= r:
                        put_px(xx, yy, check_white)

    stroke_r = max(0.75, size * 0.036)
    draw_seg(size * 0.62, size * 0.69, size * 0.68, size * 0.75, stroke_r)
    draw_seg(size * 0.68, size * 0.75, size * 0.79, size * 0.62, stroke_r)
    return bytes(buf)


def _encode_png_rgba(width: int, height: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    rows = bytearray()
    stride = width * 4
    for y in range(height):
        rows.append(0)  # filter type 0
        rows.extend(rgba[y * stride : (y + 1) * stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(rows), level=9))
        + chunk(b"IEND", b"")
    )


def build_ico_bytes(sizes: Tuple[int, ...] = SIZES) -> bytes:
    images: List[Tuple[int, bytes]] = [(s, _encode_png_rgba(s, s, _render_icon_rgba(s))) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    payload = bytearray()
    for sz, png_data in images:
        dim = 0 if sz >= 256 else sz
        entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png_data), offset))
        payload.extend(png_data)
        offset += len(png_data)
    return header + bytes(entries) + bytes(payload)


def main() -> int:
    root_dir = Path(__file__).resolve().parent.parent
    out_path = root_dir / "assets" / "reconforge.ico"
    icons_dir = root_dir / "assets" / "icons"
    public_dir = root_dir / "frontend" / "public"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    icons_dir.mkdir(parents=True, exist_ok=True)
    public_dir.mkdir(parents=True, exist_ok=True)

    ico_bytes = build_ico_bytes()
    out_path.write_bytes(ico_bytes)
    (public_dir / "favicon.ico").write_bytes(ico_bytes)

    for sz in SIZES:
        png_bytes = _encode_png_rgba(sz, sz, _render_icon_rgba(sz))
        (icons_dir / f"reconforge-{sz}.png").write_bytes(png_bytes)

    print(f"Generated {out_path} ({out_path.stat().st_size} bytes) + PNG icons ({len(SIZES)} sizes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
