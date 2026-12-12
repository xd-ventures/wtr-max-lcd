from PIL import Image

from wtrlcd import panel


def solid(color):
    return Image.new("RGB", (panel.WIDTH, panel.HEIGHT), color)


def test_rgb565_little_endian():
    assert panel.to_rgb565_le(solid((255, 0, 0)))[:2] == bytes([0x00, 0xF8])
    assert panel.to_rgb565_le(solid((0, 255, 0)))[:2] == bytes([0xE0, 0x07])
    assert panel.to_rgb565_le(solid((0, 0, 255)))[:2] == bytes([0x1F, 0x00])
    assert panel.to_rgb565_le(solid((255, 255, 255)))[:2] == bytes([0xFF, 0xFF])
    assert len(panel.to_rgb565_le(solid((1, 2, 3)))) == panel.FRAME_BYTES == 721920


def test_full_frame_matches_reference_layout():
    frames = panel.image_frames(panel.to_rgb565_le(solid((255, 0, 0))))
    assert frames[0] == bytes.fromhex("aa55aa5505000000" "04000f2f00040b00")
    assert frames[-1] == bytes.fromhex("aa55aa5506000000")
    chunks = frames[1:-1]
    assert len(chunks) == 15360  # 721920 / 47, no short tail
    assert all(len(c) == 8 + 4 + 47 for c in chunks)
    assert chunks[0][:12] == bytes.fromhex("aa55aa5508000000" "00000000")
    assert chunks[1][8:12] == (47).to_bytes(4, "little")
    assert chunks[-1][8:12] == (721920 - 47).to_bytes(4, "little")


def test_only_changed_chunks_are_sent():
    before = solid((0, 0, 0))
    after = before.copy()
    after.putpixel((0, 0), (255, 255, 255))
    frames = panel.image_frames(panel.to_rgb565_le(after), panel.to_rgb565_le(before))
    assert len(frames) == 3  # start, one chunk, end
    assert frames[1][8:14] == bytes([0, 0, 0, 0, 0xFF, 0xFF])
    assert len(panel.image_frames(panel.to_rgb565_le(before), panel.to_rgb565_le(before))) == 2


def test_commands():
    assert panel.CMD_ON == bytes.fromhex("aa55aa550b000000")
    assert panel.CMD_OFF == bytes.fromhex("aa55aa550a000000")
