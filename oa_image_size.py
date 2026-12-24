"""How big an image is, read from its own header — and the size we send by default.

WHY THIS EXISTS. The run of 20 August lost six attempts across Luma Dream Machine - Ray 2 [I2V]
and Ray 2 (Flash) [I2V] to one sentence, three attempts each, identical every time:

    The image you uploaded is too large. Please resize it to be no more than 1920x1920 pixels
    and try again.

And nothing was learned from it, because the "this model wants something smaller" vocabulary was
written from a single VIDEO message and was all about resolution and frame counts — so the
ordinary way a site says a picture is oversized matched none of it. That is fixed separately.

BUT LEARNING ONLY EVER HELPS THE SECOND ATTEMPT. This is the first one. Measured across the
pools: 18 of the 54 images are over 1920 on a side, up to 2816x1536. A picture is never REQUIRED
to be larger, 1920 is the commonest cap a site states, and every pool already holds in-bounds
files — so preferring them costs nothing and spends no attempt discovering something avoidable.

A PREFERENCE, NEVER A FILTER. If a pool holds nothing within the bound, the pick falls through to
everything it has: a too-large image is still better than no image, and a model whose only
suitable file is 2048 wide must still be exercised.

READ FROM THE HEADER, NOT BY RUNNING ffprobe. ffprobe costs roughly 150ms per file and this
question is asked on every image pick — 54 files would be eight seconds of a run spent measuring
pictures that have not changed since yesterday. PNG states its size in the first 24 bytes, JPEG
carries it in a start-of-frame marker, and WEBP has it in its chunk header. Cached by path AND
modified time, so an edited file is measured again.

ITS OWN FILE because oa_media_pools is already the largest thing in the media layer and this is a
self-contained question with no dependency on any of it — which also means a suite can drive it
directly, against real files, without standing a pool up first.
"""

import os

# The longest side we prefer to send when nothing has told us otherwise. Not chosen — this is the
# limit the site itself stated, in the message quoted above.
DEFAULT_MAX_SIDE = 1920

# Keyed by (path, mtime): an edited file must not keep an old answer.
_CACHE = {}

_JPEG_SOF = (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
             0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF)


def _png(head):
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    return (int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big"))


def _webp(fh, head):
    if head[:4] != b"RIFF" or head[8:12] != b"WEBP":
        return None
    kind = head[12:16]
    if kind == b"VP8 ":
        fh.seek(26)
        b = fh.read(4)
        if len(b) < 4:
            return None
        return (int.from_bytes(b[0:2], "little") & 0x3FFF,
                int.from_bytes(b[2:4], "little") & 0x3FFF)
    if kind == b"VP8L":
        fh.seek(21)
        raw = fh.read(4)
        if len(raw) < 4:
            return None
        b = int.from_bytes(raw, "little")
        return ((b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1)
    if kind == b"VP8X":
        fh.seek(24)
        b = fh.read(6)
        if len(b) < 6:
            return None
        return (int.from_bytes(b[0:3], "little") + 1,
                int.from_bytes(b[3:6], "little") + 1)
    return None


def _jpeg(fh, head):
    if head[:2] != b"\xff\xd8":
        return None
    fh.seek(2)
    # Bounded, so a truncated or hostile file cannot spin here.
    for _ in range(200):
        marker = fh.read(2)
        if len(marker) < 2 or marker[0] != 0xFF:
            return None
        if marker[1] in _JPEG_SOF:
            fh.read(3)                       # length (2) + precision (1)
            h = int.from_bytes(fh.read(2), "big")
            w = int.from_bytes(fh.read(2), "big")
            return (w, h)
        seg = int.from_bytes(fh.read(2), "big")
        if seg < 2:
            return None
        fh.seek(seg - 2, 1)
    return None


def dimensions(path):
    """(width, height), or None when it cannot be read cheaply. Never raises.

    None is a real answer and callers must treat it as "unknown" rather than "small" or "large".
    A format this does not parse is not a reason to stop using the file.
    """
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return None
    if key in _CACHE:
        return _CACHE[key]
    dims = None
    try:
        with open(path, "rb") as fh:
            head = fh.read(32)
            dims = _png(head) or _webp(fh, head) or _jpeg(fh, head)
            if dims and (dims[0] <= 0 or dims[1] <= 0):
                dims = None
    except Exception:
        dims = None
    _CACHE[key] = dims
    return dims


def within(path, max_side=DEFAULT_MAX_SIDE):
    """True when this image is known to fit inside max_side on both sides.

    UNKNOWN COUNTS AS WITHIN, deliberately. A format the header reader does not parse would
    otherwise be pushed to the back of every pick and effectively stop being exercised — and the
    whole point of these pools is that the advertised formats DO get exercised. The cost of being
    wrong here is one rejection that the learning now catches; the cost of the other choice is a
    file silently retiring itself.
    """
    d = dimensions(path)
    if not d:
        return True
    return max(d) <= max_side
