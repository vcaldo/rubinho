"""Accept the bounded RGB/RGBA PNG subset produced by BeamNG's render views."""
import struct
import zlib

LIMIT = 4 * 1024**2  # bytes on disk and over HTTP
MAX_WIDTH = 2048  # pixels
MAX_HEIGHT = 1536  # pixels
SIGNATURE = b"\x89PNG\r\n\x1a\n"
END = b"\0\0\0\0IEND\xaeB\x60\x82"


def decode(data):
    if not (45 <= len(data) <= LIMIT and data.startswith(SIGNATURE + b"\0\0\0\rIHDR")
            and data.endswith(END)):
        raise ValueError("Invalid photo")
    width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", data[16:29])
    if not (0 < width <= MAX_WIDTH and 0 < height <= MAX_HEIGHT and depth == 8
            and color in (2, 6) and not (compression or filtering or interlace)):
        raise ValueError("Unsupported photo format")
    # Reject metadata, additional frames, truncated writes and trailing content.
    pos, compressed = 8, bytearray()
    while pos < len(data) - len(END):
        size = int.from_bytes(data[pos:pos + 4], "big")
        end = pos + 8 + size
        if (end + 4 > len(data) - len(END)
                or pos > 8 and data[pos + 4:pos + 8] != b"IDAT"
                or zlib.crc32(data[pos + 4:end]) != int.from_bytes(data[end:end + 4], "big")):
            raise ValueError("Invalid photo chunk")
        if pos > 8:
            compressed.extend(data[pos + 8:end])
        pos = end + 4
    stride = 1 + width * (3 if color == 2 else 4)
    stream = zlib.decompressobj()
    try:
        pixels = stream.decompress(compressed, stride * height + 1)
    except zlib.error as error:
        raise ValueError("Invalid photo data") from error
    if (len(pixels) != stride * height or not stream.eof or stream.unused_data
            or max(pixels[::stride]) > 4):
        raise ValueError("Invalid photo pixels")
    return width, height, color, pixels


def validate(data):
    if decode(data)[2] != 2:
        raise ValueError("Expected an opaque photo")


def opaque(data):
    """BeamNG uses the alpha channel for render data, not transparency."""
    width, height, color, pixels = decode(data)
    if color == 2:
        return data
    # Each PNG filter predicts a channel only from that same channel. Dropping
    # every alpha byte preserves the filtered RGB values, including Paeth rows.
    stride = 1 + width * 4
    rgb = bytearray()
    for pos in range(0, len(pixels), stride):
        row = bytearray(pixels[pos:pos + stride])
        del row[4::4]
        rgb.extend(row)

    def chunk(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rgb, 2)) + END
