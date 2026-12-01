"""Pruebas del lector de DDP con una imagen sintética (sin DDP real, bytes a mano).

Sigue el mismo estilo que make_test_wavs.py: construir los bytes exactos en vez de
depender de un archivo de ejemplo. El formato real (texto ASCII de ancho fijo) se
verificó contra un DDP real hecho con HOFA CD-Burn.DDP.Master antes de escribir esto.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from make_test_wavs import pcm  # noqa: E402
from runout.core import reader  # noqa: E402
from runout.core.ddp import read_ddp_image  # noqa: E402
from runout.core.ddp.extract import extract_track_wav, suggested_filename  # noqa: E402
from runout.core.ddp.model import BYTES_PER_FRAME  # noqa: E402
from runout.core.riff import parse as parse_riff  # noqa: E402

ISRC_1 = "USABC2500001"
ISRC_2 = "USABC2500002"


def _pad(text: str, size: int) -> bytes:
    return text.encode("ascii").ljust(size)


def _ddpid(version: str, tool: str) -> bytes:
    return _pad("%s          CD     01%s" % (version, tool), 128)


def _pq_record(track_code: str, index_code: str, frame: int, isrc: str = "") -> bytes:
    mm, rem = divmod(frame, 75 * 60)
    ss, ff = divmod(rem, 75)
    text = "VVVS%s%s  %02d%02d%02d01" % (track_code, index_code, mm, ss, ff)
    if isrc:
        text += "  " + isrc
    return _pad(text, 64)


def _ddpms_record(label: str, number: int, filename: str) -> bytes:
    text = "VVVMS0        %08d        %s        %03d%s" % (number, label, len(filename), filename)
    return _pad(text, 128)


def _cdtext_stream(pack_type: int, strings: list[str]) -> bytes:
    """Empaqueta `strings` (disco, pista 1, pista 2...) como paquetes CD-TEXT de 18 bytes."""
    raw = ("\x00".join(strings) + "\x00").encode("latin-1")
    raw = raw.ljust(-(-len(raw) // 12) * 12, b"\x00")   # redondea hacia arriba a múltiplos de 12
    packs = bytearray()
    for i in range(0, len(raw), 12):
        packs += bytes([pack_type, 0, i // 12, 0]) + raw[i:i + 12] + b"\x00\x00"  # CRC no se valida
    return bytes(packs)


def _build_ddp(folder: str) -> None:
    os.makedirs(folder, exist_ok=True)
    audio = pcm(10 * BYTES_PER_FRAME, seed=7)
    with open(os.path.join(folder, "IMAGE.DAT"), "wb") as f:
        f.write(audio)

    pq = b"".join([
        _pq_record("00", "00", 0),                      # cabecera/PMA: debe ignorarse
        _pq_record("01", "00", 0, isrc=ISRC_1),          # pausa de la pista 1 (2 frames)
        _pq_record("01", "01", 2),                       # inicio real de la pista 1
        _pq_record("02", "01", 5, isrc=ISRC_2),          # pista 2, sin pausa
        _pq_record("AA", "01", 10),                      # lead-out
    ])
    with open(os.path.join(folder, "PQDESCR"), "wb") as f:
        f.write(pq)

    cdtext = (_cdtext_stream(0x80, ["Test Album", "Song One", "Song Two"])
              + _cdtext_stream(0x81, ["Test Artist"]))
    with open(os.path.join(folder, "CDTEXT.BIN"), "wb") as f:
        f.write(cdtext)

    ddpms = (_ddpms_record("PQ DESCR", len(pq), "PQDESCR")
             + _ddpms_record("CDTEXT", len(cdtext), "CDTEXT.BIN")
             + _ddpms_record("IMAGE", len(audio), "IMAGE.DAT"))
    with open(os.path.join(folder, "DDPMS"), "wb") as f:
        f.write(ddpms)

    with open(os.path.join(folder, "DDPID"), "wb") as f:
        f.write(_ddpid("DDP 2.00", "Test Tool"))


def test_read_ddp_image(tmp_path):
    folder = str(tmp_path / "ddp")
    _build_ddp(folder)
    image = read_ddp_image(folder)

    assert image.ddp_version == "DDP 2.00"
    assert image.tool == "Test Tool"
    assert image.audio_file == os.path.join(folder, "IMAGE.DAT")
    assert image.audio_frames == 10
    assert not image.warnings
    assert len(image.tracks) == 2
    assert image.album_title == "Test Album"
    assert image.performer == "Test Artist"

    t1, t2 = image.tracks
    assert (t1.number, t1.isrc, t1.start_frame, t1.index01_frame, t1.end_frame) == (1, ISRC_1, 0, 2, 5)
    assert t1.pause_frames == 2 and t1.length_frames == 5
    assert t1.title == "Song One"
    assert (t2.number, t2.isrc, t2.start_frame, t2.index01_frame, t2.end_frame) == (2, ISRC_2, 5, 5, 10)
    assert t2.pause_frames == 0 and t2.length_frames == 5
    assert t2.title == "Song Two"


def test_extract_track_wav_matches_source_bytes_and_isrc(tmp_path):
    folder = str(tmp_path / "ddp")
    _build_ddp(folder)
    image = read_ddp_image(folder)
    t1 = image.tracks[0]
    assert suggested_filename(t1) == "01 - Song One.wav"

    dest = str(tmp_path / "out" / suggested_filename(t1))
    extract_track_wav(image, t1, dest)

    riff_info = parse_riff(dest)
    assert riff_info.data.size == t1.length_frames * BYTES_PER_FRAME

    with open(dest, "rb") as f:
        f.seek(riff_info.data.data_offset)
        extracted_audio = f.read(riff_info.data.size)
    with open(image.audio_file, "rb") as f:
        f.seek(t1.start_frame * BYTES_PER_FRAME)
        expected_audio = f.read(t1.length_frames * BYTES_PER_FRAME)
    assert extracted_audio == expected_audio

    meta, status = reader.read_track(dest)
    assert not status.error
    assert meta.isrc == ISRC_1
    assert meta.title == "Song One"
    assert meta.get("album") == "Test Album"
    assert meta.get("artist") == "Test Artist"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
