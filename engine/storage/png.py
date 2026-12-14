"""Strict PNG verification with the standard library: signature, chunk CRCs, IHDR,
complete IDAT stream that decompresses to exactly the expected size, and IEND."""

from __future__ import annotations

import struct
import zlib

SIG = b"\x89PNG\r\n\x1a\n"
_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def verify_png(data: bytes) -> dict:
    res = {"ok": False, "width": None, "height": None, "bytes": len(data), "text_chunks": {}}
    if not data.startswith(SIG):
        res["error"] = "missing PNG signature"
        return res
    pos, idat, ihdr, saw_end = 8, bytearray(), None, False
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        crc_bytes = data[pos + 8 + length:pos + 12 + length]
        if len(chunk) != length or len(crc_bytes) != 4:
            res["error"] = f"truncated chunk {ctype!r}"
            return res
        if zlib.crc32(ctype + chunk) & 0xFFFFFFFF != struct.unpack(">I", crc_bytes)[0]:
            res["error"] = f"CRC mismatch in {ctype!r}"
            return res
        if ctype == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"IDAT":
            idat += chunk
        elif ctype == b"tEXt":
            k, _, v = chunk.partition(b"\x00")
            res["text_chunks"][k.decode("latin-1")] = v.decode("latin-1")[:4000]
        elif ctype == b"IEND":
            saw_end = True
            break
        pos += 12 + length
    if ihdr is None:
        res["error"] = "no IHDR"
        return res
    w, h, depth, color, _, _, interlace = ihdr
    res.update(width=w, height=h, bit_depth=depth, color_type=color)
    if not saw_end:
        res["error"] = "no IEND (file truncated)"
        return res
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as e:
        res["error"] = f"IDAT does not decompress: {e}"
        return res
    if interlace == 0 and color in _CHANNELS:
        stride = (w * _CHANNELS[color] * depth + 7) // 8
        expected = h * (stride + 1)
        if len(raw) != expected:
            res["error"] = f"pixel data size {len(raw)} != expected {expected}"
            return res
    res["ok"] = True
    return res


def encode_gray(width: int, height: int, pixel) -> bytes:
    """Tiny 8-bit grayscale PNG encoder (used to build inpaint masks). pixel(x, y) -> 0..255."""
    import struct  # noqa: PLC0415
    import zlib  # noqa: PLC0415

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes(pixel(x, y) for x in range(width)) for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def set_text(data: bytes, key: str, value: str) -> bytes:
    """Return the PNG with one text chunk set (any existing chunk with that key is replaced). The image data is not
    touched. Used to carry the source image's generation parameters onto upscaled and edited copies."""
    if not data.startswith(SIG):
        raise ValueError("not a PNG")
    out, pos = bytearray(SIG), 8
    kb = key.encode("latin-1")
    new = None
    try:
        raw = value.encode("latin-1")
        new = (b"tEXt", kb + b"\0" + raw)
    except UnicodeEncodeError:
        new = (b"iTXt", kb + b"\0\0\0\0\0" + value.encode("utf-8"))
    inserted = False
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        whole = data[pos:pos + 12 + length]
        pos += 12 + length
        if ctype in (b"tEXt", b"iTXt", b"zTXt") and chunk.split(b"\0", 1)[0] == kb:
            continue
        if ctype == b"IEND" and not inserted:
            body = new[0] + new[1]
            out += struct.pack(">I", len(new[1])) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
            inserted = True
        out += whole
    return bytes(out)
