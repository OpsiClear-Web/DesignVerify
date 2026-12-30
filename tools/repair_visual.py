"""Compare private frames from the measured visits; publish only sizes, hashes and counts."""
from __future__ import annotations

import asyncio
import base64
from hashlib import sha256
import re


# Decode even identical files. Count changed RGBA pixels in the common area,
# not compressed bytes or unmatched edges. Never run the decoder in the target.
_COMPARE = """async ([mime, ...pair]) => {
    const [a, b = a] = await Promise.all(pair.map(async ([data, [width, height]]) => {
        const image = new Image();
        image.src = `data:${mime};base64,${data}`;
        try { await image.decode(); } catch { return null; }
        return image.naturalWidth === width && image.naturalHeight === height ? image : null;
    }));
    if (!a || !b) {
        const invalid = {};
        if (!a) invalid.before = null;
        if (!b) invalid.after = null;
        return invalid;
    }
    const width = Math.min(a.naturalWidth, b.naturalWidth), height = Math.min(a.naturalHeight, b.naturalHeight);
    if (a === b) return {different_pixels: 0, compared_pixels: width * height};
    const tile = document.createElement('canvas');
    tile.width = width;
    tile.height = Math.min(height, 128);
    const ctx = tile.getContext('2d', {willReadFrequently: true});
    ctx.globalCompositeOperation = 'copy';
    function read(img, y, h) {
        ctx.drawImage(img, 0, y, width, h, 0, 0, width, h);
        return new Uint32Array(ctx.getImageData(0, 0, width, h).data.buffer);
    }
    let different = 0;
    for (let y = 0; y < height; y += tile.height) {
        const h = Math.min(tile.height, height - y);
        const x = read(a, y, h), z = read(b, y, h);
        for (let i = 0; i < x.length; i++) if (x[i] !== z[i]) ++different;
    }
    return {different_pixels: different, compared_pixels: width * height};
}"""


def _size(size):
    return isinstance(size, list) and len(size) == 2 and all(type(n) is int and n > 0 for n in size)


def _metadata(shot, mime):
    if not shot:
        return None
    data, size = shot
    if not isinstance(data, str) or not _size(size):
        return None
    try:
        image = base64.b64decode(data, validate=True)
    except ValueError:
        return None
    # Chrome can sniff a different format even when given an explicit MIME.
    if not (mime == "image/png" and image.startswith(b"\x89PNG\r\n\x1a\n") or
            mime == "image/webp" and image.startswith(b"RIFF") and image[8:12] == b"WEBP"):
        return None
    return {"size": size, "sha256": sha256(image).hexdigest()}


def _visual(before, after, mime):
    first = _metadata(before, mime)
    same = before == after
    last = first if same else _metadata(after, mime)
    result = dict(before=first, after=last, different_pixels=None, compared_pixels=None)
    if not first or not last:
        return result, None
    # Only send a repeated image to the decoder once.
    return result, [mime, before] if same else [mime, before, after]


async def compare(browser, before: dict, after: dict, mime="image/png") -> dict:
    """Preserve unpaired states and themes as gaps, never as zero differences."""
    from playwright.async_api import Error

    visuals, pairs = {}, []
    for state in before | after:
        start, finish = before.get(state, {}), after.get(state, {})
        visuals[state] = themes = {}
        for scheme in start | finish:
            themes[scheme], args = _visual(start.get(scheme), finish.get(scheme), mime)
            if args:
                pairs.append((themes[scheme], args))
    if not pairs:
        return visuals
    try:
        page = await browser.new_page(offline=True, java_script_enabled=False, service_workers="block")
    except (Error, asyncio.TimeoutError):
        return visuals
    try:
        for result, args in pairs:
            try:
                result.update(await page.evaluate(_COMPARE, args))
            except (Error, asyncio.TimeoutError):
                # No counts for an unreadable frame. Do not expose browser errors or page data.
                continue
    finally:
        await page.close()
    return visuals


def _measured(pair):
    if not isinstance(pair, dict):
        return False
    for side in ("before", "after"):
        frame = pair.get(side)
        if not isinstance(frame, dict) or not _size(frame.get("size")):
            return False
        digest = frame.get("sha256")
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            return False
    a, b = pair["before"]["size"], pair["after"]["size"]
    changed, total = pair.get("different_pixels"), pair.get("compared_pixels")
    return (type(changed) is int and type(total) is int and 0 <= changed <= total
            and total == min(a[0], b[0]) * min(a[1], b[1]))


def complete(visuals: dict) -> bool:
    """Each state needs light and every requested theme, even for nonvisual repairs."""
    return isinstance(visuals, dict) and bool(visuals) and all(
        isinstance(state, str) and state.strip() and isinstance(themes, dict) and "light" in themes
        and all(scheme in ("light", "dark") and _measured(pair) for scheme, pair in themes.items())
        for state, themes in visuals.items()
    )
