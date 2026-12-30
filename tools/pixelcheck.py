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
    raw = zlib.decompress(idat)
    expected = height * (stride + 1)
    if len(raw) != expected:
        raise ValueError("Corrupt PNG scanline length")

    recon = bytearray(height * stride)
    rows = memoryview(recon)
    low = high = 0
    prev = None
    src = 0
    for y in range(height):
        flt = raw[src]
        src += 1
        row_start = y * stride
        prev_start = row_start - stride
        if flt == 2 and y > 0:
            # Up adds each byte modulo 256. Summing only the low seven bits
            # prevents carries between bytes; XOR restores the high bits.
            if not high:
                low = int.from_bytes(b"\x7f" * stride, "big")
                high = int.from_bytes(b"\x80" * stride, "big")
            if prev is None:
                prev = int.from_bytes(recon[prev_start:row_start], "big")
            row = int.from_bytes(raw[src:src + stride], "big")
            prev = ((row & low) + (prev & low)) ^ ((row ^ prev) & high)
            rows[row_start:row_start + stride] = prev.to_bytes(stride, "big")
            src += stride
            continue
        prev = None
        # Up on the first row has an implicit all-zero previous row.
        if flt == 0 or flt == 2:
            recon[row_start:row_start + stride] = raw[src:src + stride]
            src += stride
            continue
        for x in range(stride):
            val = raw[src + x]
            a = recon[row_start + x - bpp] if x >= bpp else 0
            b = recon[prev_start + x] if y > 0 else 0
            c = recon[prev_start + x - bpp] if (y > 0 and x >= bpp) else 0
            if flt == 1:
                out = (val + a) & 0xFF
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


def _box_coords(width: int, height: int, rect: dict, dpr: float, margin: int = 0, *, inset: bool = True) -> tuple[int, int, int, int] | None:
    x0 = max(0, math.floor((rect["x"] - margin) * dpr))
    y0 = max(0, math.floor((rect["y"] - margin) * dpr))
    x1 = min(width, math.ceil((rect["x"] + rect["w"] + margin) * dpr))
    y1 = min(height, math.ceil((rect["y"] + rect["h"] + margin) * dpr))
    if x1 <= x0 or y1 <= y0:
        return None
    if inset and margin == 0 and (x1 - x0) >= 4 and (y1 - y0) >= 4:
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
    ink_imgs: tuple[tuple[int, int, bytes], tuple[int, int, bytes]] | None = None,
) -> dict | None:
    """Read hidden-ink backgrounds or estimate contrast from the original stroke pixels."""
    width, height, bg_rgb = decode_png(bg_img) if isinstance(bg_img, (bytes, bytearray)) else bg_img
    coords = _box_coords(width, height, rect, dpr, inset=ink_imgs is None)
    if coords is None:
        return None
    x0, y0, x1, y1 = coords
    if ink_imgs is not None:
        dark, light = ink_imgs
        if dark[:2] != (width, height) or light[:2] != (width, height):
            return None
        black, white = dark[2], light[2]
        # A very narrow stroke can fall entirely between grid points.
        pts = ((x, y) for y in range(y0, y1) for x in range(x0, x1))
    else:
        pts = _sample_points(x0, y0, x1, y1)

    fg_bytes = None
    if fg_img is not None:
        fw, fh, fg_bytes = decode_png(fg_img) if isinstance(fg_img, (bytes, bytearray)) else fg_img
        if fw != width or fh != height:
            return None
        stroke_samples = []
        lums = []
        for x, y in pts:
            idx = (y * width + x) * 3
            br, bg, bb = bg_rgb[idx], bg_rgb[idx + 1], bg_rgb[idx + 2]
            fr, fg, fb = fg_bytes[idx], fg_bytes[idx + 1], fg_bytes[idx + 2]
            if max(abs(fr - br), abs(fg - bg), abs(fb - bb)) >= 12:
                bl = policy.luminance((br, bg, bb))
                lums.append(bl)
                cr = policy.luminance_ratio(policy.luminance((fr, fg, fb)), bl)
                stroke_samples.append((cr, (br, bg, bb)))
        if stroke_samples:
            # The upper half estimates core glyph ink rather than anti-aliased fringes.
            stroke_samples.sort(key=lambda item: item[0])
            core = stroke_samples[len(stroke_samples) // 2:]
            min_core, worst_core_bg = core[0]
            return {
                "min_ratio": min_core,
                "median_ratio": median(cr for cr, _ in core),
                "worst_bg": f"#{worst_core_bg[0]:02x}{worst_core_bg[1]:02x}{worst_core_bg[2]:02x}",
                "bg_spread": round(max(lums) - min(lums), 4),
                "samples_n": len(core),
                "mode": "fg_diff",
            }

    # Faint strokes must use the rendered low delta, never the uncomposited source.
    fg_rgba = _parse_hex(fg_hex) if fg_bytes is None else None
    solid = policy.luminance(fg_rgba[:3]) if fg_rgba and fg_rgba[3] == 255 else None
    ratios = []
    min_lum, max_lum = 1.0, 0.0
    min_ratio = math.inf
    for x, y in pts:
        idx = (y * width + x) * 3
        r, g, b = bg_rgb[idx], bg_rgb[idx + 1], bg_rgb[idx + 2]
        if ink_imgs is not None:
            if black[idx] == white[idx] and black[idx + 1] == white[idx + 1] and black[idx + 2] == white[idx + 2]:
                # No glyph here. Repainting a gradient can change the last bit
                # of an 8-bit channel. Larger changes still invalidate the frame.
                if abs(black[idx] - r) > 1 or abs(black[idx + 1] - g) > 1 or abs(black[idx + 2] - b) > 1:
                    return None
                continue
            # At every ink pixel the actual backing must lie between both fills.
            if not (black[idx] <= r <= white[idx] and black[idx + 1] <= g <= white[idx + 1]
                    and black[idx + 2] <= b <= white[idx + 2]):
                return None
        bg = r, g, b
        bl = policy.luminance(bg)
        min_lum, max_lum = min(min_lum, bl), max(max_lum, bl)
        fl = solid
        if fl is None:
            fl = policy.luminance((fg_bytes[idx], fg_bytes[idx + 1], fg_bytes[idx + 2])
                                  if fg_bytes is not None else _over(fg_rgba, bg))
        cr = policy.luminance_ratio(fl, bl)
        ratios.append(cr)
        if cr < min_ratio:
            min_ratio = cr
            worst_bg = bg
    if not ratios:
        return None
    return {
        "min_ratio": min_ratio,
        "median_ratio": median(ratios),
        "worst_bg": f"#{worst_bg[0]:02x}{worst_bg[1]:02x}{worst_bg[2]:02x}",
        "bg_spread": round(max_lum - min_lum, 4),
        "samples_n": len(ratios),
        "mode": "fg_diff_low_delta" if fg_bytes is not None else "bg_sample",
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
