"""Pure-stdlib PNG decoding and pixel-level composited contrast sampling."""
from __future__ import annotations

import math
from statistics import median
import struct
import zlib

import policy

_PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png(data: bytes) -> tuple[int, int, bytes]:
    """Decode an 8-bit non-interlaced RGB or RGBA PNG into (width, height, rgb_bytes)."""
    if not data.startswith(_PNG_SIG):
        raise ValueError("Not a PNG image")
    pos = len(_PNG_SIG)
    width = height = bit_depth = color_type = interlace = None
    idat = bytearray()
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        pos += 8
        chunk = data[pos:pos + length]
        pos += length + 4  # skip CRC
        if kind == b"IHDR":
            width, height, bit_depth, color_type, comp, flt, interlace = struct.unpack(">IIBBBBB", chunk)
            if comp != 0 or flt != 0:
                raise ValueError("Unsupported PNG compression or filter method")
        elif kind == b"IDAT":
            idat.extend(chunk)
        elif kind == b"IEND":
            break
    if width is None or height is None:
        raise ValueError("Missing PNG IHDR chunk")
    if bit_depth != 8 or color_type not in (2, 6) or interlace != 0:
        raise ValueError(f"Unsupported PNG format (bit_depth={bit_depth}, color_type={color_type}, interlace={interlace})")
    bpp = 3 if color_type == 2 else 4
    stride = width * bpp
    raw = zlib.decompress(bytes(idat))
    expected = height * (stride + 1)
    if len(raw) != expected:
        raise ValueError("Corrupt PNG scanline length")

    recon = bytearray(height * stride)
    src = 0
    for y in range(height):
        flt = raw[src]
        src += 1
        row_start = y * stride
        prev_start = (y - 1) * stride
        for x in range(stride):
            val = raw[src + x]
            a = recon[row_start + x - bpp] if x >= bpp else 0
            b = recon[prev_start + x] if y > 0 else 0
            c = recon[prev_start + x - bpp] if (y > 0 and x >= bpp) else 0
            if flt == 0:
                out = val
            elif flt == 1:
                out = (val + a) & 0xFF
            elif flt == 2:
                out = (val + b) & 0xFF
            elif flt == 3:
                out = (val + ((a + b) >> 1)) & 0xFF
            elif flt == 4:
                out = (val + _paeth(a, b, c)) & 0xFF
            else:
                raise ValueError(f"Unsupported PNG filter byte {flt}")
            recon[row_start + x] = out
        src += stride

    if bpp == 3:
        return width, height, bytes(recon)

    # Composite RGBA over white so downstream luminance math always gets opaque RGB.
    rgb = bytearray(width * height * 3)
    j = 0
    for i in range(0, len(recon), 4):
        r, g, b, a = recon[i], recon[i + 1], recon[i + 2], recon[i + 3]
        if a == 255:
            rgb[j], rgb[j + 1], rgb[j + 2] = r, g, b
        elif a == 0:
            rgb[j], rgb[j + 1], rgb[j + 2] = 255, 255, 255
        else:
            rgb[j] = round(255 + (r - 255) * a / 255)
            rgb[j + 1] = round(255 + (g - 255) * a / 255)
            rgb[j + 2] = round(255 + (b - 255) * a / 255)
        j += 3
    return width, height, bytes(rgb)


def _parse_hex(value: str) -> tuple[int, int, int, int]:
    raw = value.lstrip("#")
    if len(raw) == 6:
        return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), 255
    if len(raw) == 8:
        return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), int(raw[6:8], 16)
    raise ValueError(f"Expected #RRGGBB or #RRGGBBAA, got {value!r}")


def _over(fg: tuple[int, int, int, int], bg: tuple[int, int, int]) -> tuple[float, float, float]:
    a = fg[3] / 255
    return (
        bg[0] + (fg[0] - bg[0]) * a,
        bg[1] + (fg[1] - bg[1]) * a,
        bg[2] + (fg[2] - bg[2]) * a,
    )


def _ratio(fg_rgb: tuple[float, float, float], bg_rgb: tuple[float, float, float]) -> float:
    la = policy.luminance(list(fg_rgb))
    lb = policy.luminance(list(bg_rgb))
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def contrast_floor(text_px: float, weight: float, limits: dict) -> float:
    large = (text_px >= limits["large_pt"] * 4 / 3
             or text_px >= limits["bold_pt"] * 4 / 3 and weight >= limits["bold_weight"])
    return float(limits["ui_ratio"] if large else limits["text_ratio"])


def shown_ratio(ratio: float, limits: dict) -> str:
    value = round(ratio, 2)
    for limit in (limits["ui_ratio"], limits["text_ratio"]):
        if ratio < limit <= value:
            return f"<{limit:g}:1"
    return f"{value:.2f}:1"


def _box_coords(width: int, height: int, rect: dict, dpr: float, margin: int = 0) -> tuple[int, int, int, int] | None:
    x0 = max(0, math.floor((rect["x"] - margin) * dpr))
    y0 = max(0, math.floor((rect["y"] - margin) * dpr))
    x1 = min(width, math.ceil((rect["x"] + rect["w"] + margin) * dpr))
    y1 = min(height, math.ceil((rect["y"] + rect["h"] + margin) * dpr))
    if x1 <= x0 or y1 <= y0:
        return None
    if margin == 0 and (x1 - x0) >= 4 and (y1 - y0) >= 4:
        x0 += 1
        y0 += 1
        x1 -= 1
        y1 -= 1
    return x0, y0, x1, y1


def _sample_points(x0: int, y0: int, x1: int, y1: int, max_samples: int = 400) -> list[tuple[int, int]]:
    w, h = x1 - x0, y1 - y0
    total = w * h
    if total <= max_samples:
        return [(x, y) for y in range(y0, y1) for x in range(x0, x1)]
    step = math.sqrt(total / max_samples)
    nx = max(1, min(w, round(w / step)))
    ny = max(1, min(h, round(h / step)))
    xs = [x0 + round((i + 0.5) * (w - 1) / max(1, nx)) if nx > 1 else (x0 + x1) // 2 for i in range(nx)]
    ys = [y0 + round((j + 0.5) * (h - 1) / max(1, ny)) if ny > 1 else (y0 + y1) // 2 for j in range(ny)]
    return [(x, y) for y in ys for x in xs]


def sample_box_contrast(
    bg_img: tuple[int, int, bytes] | bytes,
    fg_hex: str,
    rect: dict,
    *,
    dpr: float = 1.0,
    fg_img: tuple[int, int, bytes] | bytes | None = None,
) -> dict | None:
    """Sample worst-case and median WCAG contrast over a box inside a rendered screenshot."""
    width, height, bg_rgb = decode_png(bg_img) if isinstance(bg_img, (bytes, bytearray)) else bg_img
    coords = _box_coords(width, height, rect, dpr)
    if coords is None:
        return None
    x0, y0, x1, y1 = coords
    pts = _sample_points(x0, y0, x1, y1)
    if not pts:
        return None

    fg_rgba = _parse_hex(fg_hex)
    ratios: list[float] = []
    lums: list[float] = []
    worst_bg = (0, 0, 0)
    min_ratio = math.inf

    if fg_img is not None:
        fw, fh, fg_bytes = decode_png(fg_img) if isinstance(fg_img, (bytes, bytearray)) else fg_img
        if fw == width and fh == height:
            stroke_samples: list[tuple[float, tuple[int, int, int]]] = []
            for x, y in pts:
                idx = (y * width + x) * 3
                br, bg, bb = bg_rgb[idx], bg_rgb[idx + 1], bg_rgb[idx + 2]
                fr, fg, fb = fg_bytes[idx], fg_bytes[idx + 1], fg_bytes[idx + 2]
                dist = max(abs(fr - br), abs(fg - bg), abs(fb - bb))
                if dist >= 12:
                    bl = policy.luminance((br, bg, bb))
                    lums.append(bl)
                    cr = _ratio((fr, fg, fb), (br, bg, bb))
                    stroke_samples.append((cr, (br, bg, bb)))
            if stroke_samples:
                # Top-contrast stroke pixels represent core glyph ink rather than anti-aliased fringes.
                stroke_samples.sort(key=lambda item: item[0])
                core = stroke_samples[len(stroke_samples) // 2:]
                min_core, worst_core_bg = core[0]
                core_ratios = [cr for cr, _ in core]
                return {
                    "min_ratio": round(min_core, 4),
                    "median_ratio": round(float(median(core_ratios)), 4),
                    "worst_bg": f"#{worst_core_bg[0]:02x}{worst_core_bg[1]:02x}{worst_core_bg[2]:02x}",
                    "bg_spread": round(max(lums) - min(lums), 4),
                    "samples_n": len(core),
                    "mode": "fg_diff",
                }
            # Faint or invisible text (all channel deltas < 12): compute actual rendered pixel ratios
            # instead of falling back to uncomposited fg_hex which would false-pass.
            low_samples: list[tuple[float, tuple[int, int, int]]] = []
            low_lums: list[float] = []
            for x, y in pts:
                idx = (y * width + x) * 3
                br, bg, bb = bg_rgb[idx], bg_rgb[idx + 1], bg_rgb[idx + 2]
                fr, fg, fb = fg_bytes[idx], fg_bytes[idx + 1], fg_bytes[idx + 2]
                low_lums.append(policy.luminance((br, bg, bb)))
                cr = _ratio((fr, fg, fb), (br, bg, bb))
                low_samples.append((cr, (br, bg, bb)))
            low_samples.sort(key=lambda item: item[0])
            min_low, worst_low_bg = low_samples[0]
            low_ratios = [cr for cr, _ in low_samples]
            return {
                "min_ratio": round(min_low, 4),
                "median_ratio": round(float(median(low_ratios)), 4),
                "worst_bg": f"#{worst_low_bg[0]:02x}{worst_low_bg[1]:02x}{worst_low_bg[2]:02x}",
                "bg_spread": round(max(low_lums) - min(low_lums), 4),
                "samples_n": len(low_samples),
                "mode": "fg_diff_low_delta",
            }

    for x, y in pts:
        idx = (y * width + x) * 3
        bg = (bg_rgb[idx], bg_rgb[idx + 1], bg_rgb[idx + 2])
        fg = _over(fg_rgba, bg)
        bl = policy.luminance(list(bg))
        lums.append(bl)
        cr = _ratio(fg, bg)
        ratios.append(cr)
        if cr < min_ratio:
            min_ratio = cr
            worst_bg = bg

    return {
        "min_ratio": round(min_ratio, 4),
        "median_ratio": round(float(median(ratios)), 4),
        "worst_bg": f"#{worst_bg[0]:02x}{worst_bg[1]:02x}{worst_bg[2]:02x}",
        "bg_spread": round(max(lums) - min(lums), 4),
        "samples_n": len(ratios),
        "mode": "bg_sample",
    }


def box_diff_pixels(
    before_img: tuple[int, int, bytes] | bytes,
    after_img: tuple[int, int, bytes] | bytes,
    rect: dict,
    *,
    dpr: float = 1.0,
    margin: int = 6,
    threshold: int = 8,
) -> int:
    """Count pixels inside rect (expanded by margin) that changed beyond threshold between two frames."""
    w1, h1, b1 = decode_png(before_img) if isinstance(before_img, (bytes, bytearray)) else before_img
    w2, h2, b2 = decode_png(after_img) if isinstance(after_img, (bytes, bytearray)) else after_img
    if w1 != w2 or h1 != h2:
        return 0
    coords = _box_coords(w1, h1, rect, dpr, margin=margin)
    if coords is None:
        return 0
    x0, y0, x1, y1 = coords
    changed = 0
    for y in range(y0, y1):
        row = y * w1 * 3
        for x in range(x0, x1):
            idx = row + x * 3
            if (abs(b1[idx] - b2[idx]) > threshold
                    or abs(b1[idx + 1] - b2[idx + 1]) > threshold
                    or abs(b1[idx + 2] - b2[idx + 2]) > threshold):
                changed += 1
    return changed
