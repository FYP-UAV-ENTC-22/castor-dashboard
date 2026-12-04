import os, random, struct, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from swarmgcs import rtcm
from swarmgcs.px4 import mav, mode_name


def mk(mid, n):
    return rtcm.build(bytes([mid >> 4, (mid & 15) << 4]) + bytes(random.randrange(256) for _ in range(n - 2)))


def test_framer_any_chunking_and_noise():
    random.seed(1)
    fs = [mk(random.choice([1002, 1097, 1127]), random.randrange(8, 400)) for _ in range(300)]
    s = b"".join(random.randbytes(random.randrange(0, 9)).replace(b"\xd3", b"") + f for f in fs)
    fr, out, i = rtcm.Framer(), [], 0
    while i < len(s):
        n = random.randrange(1, 60); out += fr.feed(s[i:i + n]); i += n
    assert out == fs


def test_framer_recovers_from_corruption():
    a, b = mk(1097, 100), mk(1002, 90)
    bad = bytearray(a); bad[40] ^= 1
    fr = rtcm.Framer()
    assert fr.feed(bytes(bad) + b + a)[-2:] == [b, a] and fr.crc_errors


def test_blocks_whole_frames_in_order():
    q = rtcm.SendQueue(); fs = [mk(i, n) for i, n in ((1097, 95), (1107, 65), (1117, 51), (1127, 22), (1010, 87), (1002, 130))]
    for f in fs: q.push(0, rtcm.msg_id(f), f)
    blocks = []
    while (b := q.pop_block()): blocks.append(b[2])
    assert b"".join(blocks) == b"".join(fs) and all(len(b) <= 180 for b in blocks) and len(blocks) == 3


def test_large_frame_fragments_follow_spec():
    for n in (181, 360, 540, 720):
        pk, s = rtcm.packets(bytes(n), 33)
        assert b"".join(d for _, d in pk) == bytes(n) and s == 34
        assert all(f & 1 and f >> 3 == 1 for f, _ in pk) and [f >> 1 & 3 for f, _ in pk] == list(range(len(pk)))
        assert len(pk) == 4 or len(pk[-1][1]) < 180
    pk, _ = rtcm.packets(bytes(1029), 0)
    assert not any(f & 1 for f, _ in pk) and sum(len(d) for _, d in pk) == 1029


def test_stale_dropped():
    q = rtcm.SendQueue(); f = mk(1097, 50)
    q.push(0, 1097, f); q.push(2, 1097, f)
    assert len(q.q) == 1 and q.dropped == 1


def test_base_position_roundtrip():
    x = (1100000.1234, 6200000.5, 750000.25); v = 1006
    bits = format(1006, "012b") + format(7, "012b") + "0" * 10
    for k, c in enumerate(x): bits += format(round(c * 1e4) & (1 << 38) - 1, "038b") + ("00" if k < 2 else "")
    bits += format(0, "016b"); bits += "0" * (-len(bits) % 8)
    f = rtcm.build(int(bits, 2).to_bytes(len(bits) // 8, "big"))
    assert all(abs(a - b) < 1e-3 for a, b in zip(rtcm.base_position(f), x))


def test_modes():
    assert mode_name(3 << 16) == "Position" and mode_name(4 << 16 | 5 << 24) == "Return" and mode_name(6 << 16) == "Offboard"
    assert mode_name(0, 3) == "Stabilize" and mode_name(5, 3) == "Loiter" and mode_name(16, 3) == "PosHold" and mode_name(99, 3) == "Mode 99"
