"""Pruebas del creador y el lector estricto de BIN/CUE.

Sigue el mismo estilo que make_test_wavs.py/test_ddp.py: construir los bytes
exactos a mano (WAV, AIFF, un .cue manipulado) en vez de depender de archivos
de ejemplo.
"""
from __future__ import annotations

import hashlib
import math
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from make_test_wavs import chunk, fmt_chunk, pcm, riff  # noqa: E402
from runout.core.bincue import reader, rules, sources  # noqa: E402
from runout.core.bincue.errors import (BinCueChecksumMismatch, BinCuePathError,  # noqa: E402
                                       BinCueStructureError, BinCueUnverified)
from runout.core.bincue.legal import DISCLAIMER  # noqa: E402
from runout.core.bincue.model import BinCueProject, BinCueTrack  # noqa: E402
from runout.core.bincue.writer import write_master  # noqa: E402
from runout.core.redbook import (BYTES_PER_FRAME, MAX_TRACKS, MIN_TRACK_FRAMES,  # noqa: E402
                                 frame_to_mmssff)
from runout.i18n import tr  # noqa: E402

ISRC_1 = "USABC2500001"
ISRC_2 = "USABC2500002"
CATALOG = "012345678905"   # UPC-A de 12 dígitos con dígito de control válido


# --- helpers de construcción ------------------------------------------------------

def _wav(path: str, n_frames: int, seed: int, **fmt_kwargs) -> bytes:
    """Escribe un WAV de `n_frames` frames de CD (2352 bytes) y devuelve el PCM."""
    data = pcm(n_frames * BYTES_PER_FRAME, seed)
    with open(path, "wb") as f:
        f.write(riff([fmt_chunk(**fmt_kwargs), chunk(b"data", data)]))
    return data


def _wav_extensible(path: str, n_frames: int, seed: int, sub_format: bytes) -> bytes:
    data = pcm(n_frames * BYTES_PER_FRAME, seed)
    base = struct.pack("<HHIIHH", 0xFFFE, 2, 44100, 44100 * 4, 4, 16)
    ext = struct.pack("<H", 22) + struct.pack("<H", 16) + struct.pack("<I", 0) + sub_format
    with open(path, "wb") as f:
        f.write(riff([chunk(b"fmt ", base + ext), chunk(b"data", data)]))
    return data


def _ieee_extended(rate: float) -> bytes:
    exponent = math.floor(math.log2(rate))
    mantissa = round(rate / (2.0 ** (exponent - 63)))
    return struct.pack(">H", exponent + 16383) + struct.pack(">Q", mantissa)


def _aiff(path: str, n_frames: int, seed: int, compression: bytes | None = None) -> bytes:
    """AIFF (o AIFC si se da `compression`) PCM 16-bit/44.1kHz estéreo, big-endian."""
    data_le = pcm(n_frames * BYTES_PER_FRAME, seed)
    # el PCM "canónico" de prueba está en little-endian (como escribe _wav); para
    # construir el AIFF equivalente se invierte cada muestra de 16 bits a big-endian.
    import array
    samples = array.array("h")
    samples.frombytes(data_le)
    samples.byteswap()
    data_be = samples.tobytes()

    comm_fixed = struct.pack(">HIH", 2, n_frames * BYTES_PER_FRAME // 4, 16) + _ieee_extended(44100.0)
    comm = comm_fixed + (compression + b"\x00compressed\x00" if compression else b"")
    if compression and len(comm) % 2:
        comm += b"\x00"
    ssnd = struct.pack(">II", 0, 0) + data_be
    form_type = b"AIFC" if compression else b"AIFF"

    def iff_chunk(cid, payload):
        pad = b"\x00" if len(payload) & 1 else b""
        return struct.pack(">4sI", cid, len(payload)) + payload + pad

    body = form_type + iff_chunk(b"COMM", comm) + iff_chunk(b"SSND", ssnd)
    with open(path, "wb") as f:
        f.write(struct.pack(">4sI", b"FORM", len(body)) + body)
    return data_le   # lo que se espera encontrar en el .bin, ya en little-endian


def _track(number, source_path, **kw) -> BinCueTrack:
    kw.setdefault("title", "Track %d" % number)
    kw.setdefault("isrc", "")
    return BinCueTrack(number=number, source_path=source_path, **kw)


def _project(tracks, **kw) -> BinCueProject:
    return BinCueProject(tracks=tracks, **kw)


# --- positivos ---------------------------------------------------------------------

def test_write_master_is_byte_exact(tmp_path):
    p1, p2 = str(tmp_path / "01.wav"), str(tmp_path / "02.wav")
    d1 = _wav(p1, 400, 1)
    d2 = _wav(p2, 500, 2)
    t1 = _track(1, p1, isrc=ISRC_1, performer="Artist")
    t2 = _track(2, p2, isrc=ISRC_2, performer="Artist", index01_frame=150)   # 2s de pausa
    project = _project([t1, t2], album_title="Album", performer="Artist", catalog=CATALOG)

    dest = str(tmp_path / "out")
    calls = []
    result = write_master(project, dest, "album", on_progress=lambda a, b: calls.append((a, b)))
    assert result.ok, result.message

    expected = d1 + b"\x00" * (150 * BYTES_PER_FRAME) + d2
    # d1 y d2 ya son múltiplos exactos de 2352 bytes (400 y 500 frames completos)
    with open(result.bin_path, "rb") as f:
        actual = f.read()
    assert actual == expected
    assert len(actual) % BYTES_PER_FRAME == 0
    assert result.padding_log == {1: 0, 2: 0}

    # progreso: no decreciente y termina en el total real de bytes del .bin
    assert calls
    assert all(a <= b for a, b in calls)
    assert all(calls[i][0] <= calls[i + 1][0] for i in range(len(calls) - 1))
    assert calls[-1][0] == calls[-1][1] == len(actual)


def test_padding_is_logged_and_added(tmp_path):
    """400 frames * 2352 + 100 bytes sueltos: debe rellenarse hasta el siguiente sector."""
    path = str(tmp_path / "01.wav")
    raw = pcm(400 * BYTES_PER_FRAME + 100, seed=9)
    with open(path, "wb") as f:
        f.write(riff([fmt_chunk(), chunk(b"data", raw)]))
    t1 = _track(1, path)
    project = _project([t1])
    result = write_master(project, str(tmp_path / "out"), "a")
    assert result.ok, result.message
    assert result.padding_log == {1: BYTES_PER_FRAME - 100}
    with open(result.bin_path, "rb") as f:
        actual = f.read()
    assert actual == raw + b"\x00" * (BYTES_PER_FRAME - 100)


def test_aiff_source_is_byteswapped_into_the_bin(tmp_path):
    wav_path = str(tmp_path / "01.wav")
    aiff_path = str(tmp_path / "02.aiff")
    d1 = _wav(wav_path, 400, 1)
    d2 = _aiff(aiff_path, 400, 2)
    t1 = _track(1, wav_path)
    t2 = _track(2, aiff_path, index01_frame=0)
    project = _project([t1, t2])
    result = write_master(project, str(tmp_path / "out"), "a")
    assert result.ok, result.message
    with open(result.bin_path, "rb") as f:
        actual = f.read()
    assert actual == d1 + d2


def test_wave_format_extensible_pcm_is_accepted(tmp_path):
    p1 = str(tmp_path / "01.wav")
    p2 = str(tmp_path / "02.wav")
    d1 = _wav_extensible(p1, 400, 1, sources.riff.PCM_SUBTYPE_GUID)
    d2 = _wav(p2, 400, 1)   # mismo PCM "normal" para comparar byte a byte
    for p, d in ((p1, d1), (p2, d2)):
        project = _project([_track(1, p)])
        result = write_master(project, str(tmp_path / ("out_%s" % os.path.basename(p))), "a")
        assert result.ok, result.message
        with open(result.bin_path, "rb") as f:
            assert f.read() == d


def test_wave_format_extensible_non_pcm_is_rejected(tmp_path):
    p = str(tmp_path / "01.wav")
    _wav_extensible(p, 400, 1, b"\x02" * 16)   # GUID distinto al de PCM
    project = _project([_track(1, p)])
    result = write_master(project, str(tmp_path / "out"), "a")
    assert not result.ok
    assert not os.path.isdir(str(tmp_path / "out"))


def test_checksum_file_matches_independent_md5(tmp_path):
    p = str(tmp_path / "01.wav")
    _wav(p, 400, 1)
    project = _project([_track(1, p)])
    result = write_master(project, str(tmp_path / "out"), "a")
    assert result.ok, result.message
    with open(result.bin_path, "rb") as f:
        bin_md5 = hashlib.md5(f.read()).hexdigest()
    with open(result.cue_path, "rb") as f:
        cue_md5 = hashlib.md5(f.read()).hexdigest()
    with open(result.checksum_path, "rb") as f:
        checksum_text = f.read().decode("ascii")
    assert "%s *a.bin" % bin_md5 in checksum_text
    assert "%s *a.cue" % cue_md5 in checksum_text
    assert checksum_text.endswith("\r\n")


def test_cue_is_canonical(tmp_path):
    p = str(tmp_path / "01.wav")
    _wav(p, 400, 1)
    t = _track(1, p, title='Say "Hi"', isrc=ISRC_1)
    project = _project([t], album_title="Album", performer="Artist")
    result = write_master(project, str(tmp_path / "out"), "a")
    assert result.ok, result.message
    with open(result.cue_path, "rb") as f:
        raw = f.read()
    text = raw.decode("latin-1")
    assert "\r\n" in text and "\n\n" not in text.replace("\r\n", "\n")
    assert 'REM GENERATOR "runout"' in text
    assert "REM BIN_MD5 \"%s\"" % hashlib.md5(
        open(result.bin_path, "rb").read()).hexdigest() in text
    assert "Say 'Hi'" in text          # comilla interna sustituida
    assert "PREGAP" not in text and "POSTGAP" not in text
    assert 'FILE "a.bin" BINARY' in text


def test_pq_sheet_has_disclaimer_and_padding(tmp_path):
    path = str(tmp_path / "01.wav")
    raw = pcm(400 * BYTES_PER_FRAME + 10, seed=1)
    with open(path, "wb") as f:
        f.write(riff([fmt_chunk(), chunk(b"data", raw)]))
    project = _project([_track(1, path)])
    result = write_master(project, str(tmp_path / "out"), "a")
    assert result.ok, result.message
    with open(result.pq_sheet_path, encoding="utf-8") as f:
        text = f.read()
    assert tr(DISCLAIMER) in text
    assert str(BYTES_PER_FRAME - 10) in text   # bytes de padding de la pista 1
    assert os.path.isfile(os.path.splitext(result.pq_sheet_path)[0] + ".pdf") is False  # el .pdf lo hace la UI


def test_pq_sheet_duration_and_sectors_do_not_double_count_the_pause(tmp_path):
    """Duration = pausa + audio (como el Duration del lector DDP); Sectors = solo audio."""
    p1 = str(tmp_path / "01.wav")
    p2 = str(tmp_path / "02.wav")
    _wav(p1, 400, 1)
    _wav(p2, 500, 2)
    project = _project([_track(1, p1), _track(2, p2, index01_frame=150)])   # 2s de pausa
    result = write_master(project, str(tmp_path / "out"), "a")
    assert result.ok, result.message
    t2 = result.project.tracks[1]
    assert t2.pause_frames == 150
    assert t2.length_frames == 150 + 500          # pausa + audio, sin duplicar
    with open(result.pq_sheet_path, encoding="utf-8") as f:
        text = f.read()
    for line in text.splitlines():
        if line.startswith("2 |"):
            cols = [c.strip() for c in line.split("|")]
            # #, title, isrc, INDEX00, INDEX01, Duration, Sectors, Padding
            assert cols[5] == frame_to_mmssff(150 + 500)
            assert cols[6] == "500"                # sectores de audio, sin la pausa
            break
    else:
        pytest.fail("track 2 row not found in the PQ sheet")


def test_read_strict_verifies_freshly_written_output(tmp_path):
    p = str(tmp_path / "01.wav")
    _wav(p, 400, 1)
    project = _project([_track(1, p)])
    result = write_master(project, str(tmp_path / "out"), "a")
    assert result.ok, result.message
    disc = reader.read_strict(result.cue_path)
    assert disc.verified
    assert disc.bin_path == result.bin_path


def test_self_check_failure_leaves_no_files(tmp_path, monkeypatch):
    p = str(tmp_path / "01.wav")
    _wav(p, 400, 1)
    project = _project([_track(1, p)])
    dest = str(tmp_path / "out")

    def boom(*a, **k):
        raise BinCueStructureError("forced failure")

    import runout.core.bincue.writer as writer_module
    monkeypatch.setattr(writer_module, "read_strict", boom)
    result = write_master(project, dest, "a")
    assert not result.ok
    assert os.path.isdir(dest)
    assert os.listdir(dest) == []


# --- negativos: metadatos y formato -------------------------------------------------

@pytest.mark.parametrize("kwargs", [{"bits": 24}, {"channels": 1}, {"rate": 48000}])
def test_rejects_non_red_book_wav(tmp_path, kwargs):
    p = str(tmp_path / "01.wav")
    _wav(p, 400, 1, **kwargs)
    project = _project([_track(1, p)])
    dest = str(tmp_path / "out")
    result = write_master(project, dest, "a")
    assert not result.ok
    assert not os.path.isdir(dest)


def test_rejects_track_shorter_than_minimum(tmp_path):
    p = str(tmp_path / "01.wav")
    _wav(p, MIN_TRACK_FRAMES - 1, 1)
    project = _project([_track(1, p)])
    result = write_master(project, str(tmp_path / "out"), "a")
    assert not result.ok


def test_accepts_minimum_length_track(tmp_path):
    p = str(tmp_path / "01.wav")
    _wav(p, MIN_TRACK_FRAMES, 1)
    project = _project([_track(1, p)])
    result = write_master(project, str(tmp_path / "out"), "a")
    assert result.ok, result.message


def test_rejects_more_than_max_tracks(tmp_path):
    p = str(tmp_path / "01.wav")
    _wav(p, MIN_TRACK_FRAMES, 1)
    tracks = [_track(i + 1, p) for i in range(MAX_TRACKS + 1)]
    result = write_master(_project(tracks), str(tmp_path / "out"), "a")
    assert not result.ok


def test_accepts_max_tracks_boundary(tmp_path):
    p = str(tmp_path / "01.wav")
    _wav(p, MIN_TRACK_FRAMES, 1)
    tracks = [_track(i + 1, p) for i in range(MAX_TRACKS)]
    result = write_master(_project(tracks), str(tmp_path / "out"), "a")
    assert result.ok, result.message


def test_rejects_invalid_isrc(tmp_path):
    p = str(tmp_path / "01.wav")
    _wav(p, 400, 1)
    project = _project([_track(1, p, isrc="NOT-AN-ISRC")])
    result = write_master(project, str(tmp_path / "out"), "a")
    assert not result.ok


def test_rejects_invalid_catalog_checksum(tmp_path):
    p = str(tmp_path / "01.wav")
    _wav(p, 400, 1)
    project = _project([_track(1, p)], catalog="012345678901")   # dígito de control incorrecto
    result = write_master(project, str(tmp_path / "out"), "a")
    assert not result.ok


def test_rejects_non_latin1_text(tmp_path):
    p = str(tmp_path / "01.wav")
    _wav(p, 400, 1)
    project = _project([_track(1, p, title="Café ☕")])
    dest = str(tmp_path / "out")
    result = write_master(project, dest, "a")
    assert not result.ok
    assert not os.path.isdir(dest)


# --- overburn -----------------------------------------------------------------------

def test_overburn_warn_needs_confirmation_then_succeeds(tmp_path):
    # el audio real se mantiene pequeño: la duración de sobra la pone una pausa
    # larga (bytes a cero, rápidos de escribir), no megas de PCM aleatorio.
    from runout.core.redbook import OVERBURN_WARN_FRAMES
    p = str(tmp_path / "01.wav")
    _wav(p, MIN_TRACK_FRAMES, 1)
    project = _project([_track(1, p, index01_frame=OVERBURN_WARN_FRAMES + 10)])
    dest = str(tmp_path / "out")
    result = write_master(project, dest, "a")
    assert not result.ok and result.needs_overburn_confirm
    assert not os.path.isdir(dest)
    result2 = write_master(project, dest, "a", confirmed_overburn=True)
    assert result2.ok, result2.message
    assert result2.overburn == "warn"


def test_overburn_hard_block_cannot_be_confirmed(tmp_path):
    from runout.core.redbook import OVERBURN_BLOCK_FRAMES
    p = str(tmp_path / "01.wav")
    _wav(p, MIN_TRACK_FRAMES, 1)
    project = _project([_track(1, p, index01_frame=OVERBURN_BLOCK_FRAMES + 10)])
    dest = str(tmp_path / "out")
    result = write_master(project, dest, "a", confirmed_overburn=True)
    assert not result.ok
    assert not result.needs_overburn_confirm
    assert not os.path.isdir(dest)


# --- lector estricto: excepciones ----------------------------------------------------

def _write_cue(folder, name, text):
    path = os.path.join(folder, name)
    with open(path, "wb") as f:
        f.write(text.encode("latin-1"))
    return path


@pytest.mark.parametrize("bad_file", ['"../../etc/passwd"', '"C:\\windows\\system32"',
                                      r'"..\..\secret"'])
def test_path_traversal_is_rejected(tmp_path, bad_file):
    cue = _write_cue(str(tmp_path), "evil.cue",
                     'FILE %s BINARY\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n' % bad_file)
    with pytest.raises(BinCuePathError):
        reader.read_strict(cue)


def test_truncated_bin_is_rejected(tmp_path):
    with open(str(tmp_path / "m.bin"), "wb") as f:
        f.write(b"\x00" * 100)
    cue = _write_cue(str(tmp_path), "m.cue",
                     'REM BIN_MD5 "abc"\nFILE "m.bin" BINARY\n  TRACK 01 AUDIO\n'
                     '    INDEX 01 00:00:00\n')
    with pytest.raises(BinCueStructureError):
        reader.read_strict(cue)


def test_index_out_of_order_is_rejected(tmp_path):
    with open(str(tmp_path / "m.bin"), "wb") as f:
        f.write(b"\x00" * (10 * BYTES_PER_FRAME))
    md5 = hashlib.md5(b"\x00" * (10 * BYTES_PER_FRAME)).hexdigest()
    cue = _write_cue(str(tmp_path), "m.cue",
                     'REM BIN_MD5 "%s"\nFILE "m.bin" BINARY\n'
                     '  TRACK 01 AUDIO\n    INDEX 01 00:00:05\n'
                     '  TRACK 02 AUDIO\n    INDEX 01 00:00:02\n' % md5)
    with pytest.raises(BinCueStructureError):
        reader.read_strict(cue)


def test_index_beyond_bin_is_rejected(tmp_path):
    with open(str(tmp_path / "m.bin"), "wb") as f:
        f.write(b"\x00" * (10 * BYTES_PER_FRAME))
    md5 = hashlib.md5(b"\x00" * (10 * BYTES_PER_FRAME)).hexdigest()
    cue = _write_cue(str(tmp_path), "m.cue",
                     'REM BIN_MD5 "%s"\nFILE "m.bin" BINARY\n'
                     '  TRACK 01 AUDIO\n    INDEX 01 00:05:00\n' % md5)
    with pytest.raises(BinCueStructureError):
        reader.read_strict(cue)


def test_md5_mismatch_is_a_hard_stop_never_bypassed(tmp_path):
    with open(str(tmp_path / "m.bin"), "wb") as f:
        f.write(b"\x00" * BYTES_PER_FRAME)
    cue = _write_cue(str(tmp_path), "m.cue",
                     'REM BIN_MD5 "%s"\nFILE "m.bin" BINARY\n'
                     '  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n' % ("0" * 32))
    with pytest.raises(BinCueChecksumMismatch):
        reader.read_strict(cue)
    with pytest.raises(BinCueChecksumMismatch):
        reader.read_strict(cue, allow_unverified=True)   # nunca se puede saltar un hash que no coincide


def test_unverified_needs_explicit_confirmation(tmp_path):
    with open(str(tmp_path / "m.bin"), "wb") as f:
        f.write(b"\x00" * BYTES_PER_FRAME)
    cue = _write_cue(str(tmp_path), "m.cue",
                     'FILE "m.bin" BINARY\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n')
    with pytest.raises(BinCueUnverified):
        reader.read_strict(cue)
    disc = reader.read_strict(cue, allow_unverified=True)
    assert not disc.verified


def test_checksum_md5_sidecar_file_is_also_accepted(tmp_path):
    data = b"\x00" * BYTES_PER_FRAME
    with open(str(tmp_path / "m.bin"), "wb") as f:
        f.write(data)
    md5 = hashlib.md5(data).hexdigest()
    with open(str(tmp_path / "CHECKSUM.MD5"), "w") as f:
        f.write("%s *m.bin\r\n" % md5)
    cue = _write_cue(str(tmp_path), "m.cue",
                     'FILE "m.bin" BINARY\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n')
    disc = reader.read_strict(cue)
    assert disc.verified


# --- CD-Text (ver también tests/test_cdtext.py para el generador de paquetes en sí) ----

def test_write_master_includes_a_valid_cdtext_file_when_there_is_data(tmp_path):
    p1 = str(tmp_path / "01.wav")
    _wav(p1, 400, 1)
    t1 = _track(1, p1, isrc=ISRC_1, performer="Artist")
    project = _project([t1], album_title="Album", performer="Artist", catalog=CATALOG)

    dest = str(tmp_path / "out")
    result = write_master(project, dest, "album")
    assert result.ok, result.message
    assert result.cdtext_path and os.path.isfile(result.cdtext_path)
    assert os.path.getsize(result.cdtext_path) % 18 == 0

    with open(result.cue_path, encoding="latin-1") as f:
        cue_text = f.read()
    assert 'CDTEXTFILE "album.cdt"' in cue_text

    # re-comprobación independiente (write_master ya hizo su propia autocomprobación)
    disc = reader.read_strict(result.cue_path)
    assert disc.verified and disc.cue.cdtext_filename == "album.cdt"


def test_write_master_without_any_cdtext_data_produces_no_cdt_file(tmp_path):
    p1 = str(tmp_path / "01.wav")
    _wav(p1, 400, 1)
    t1 = _track(1, p1, title="", isrc="")   # sin título, intérprete ni ISRC
    project = _project([t1])   # sin álbum, intérprete ni catálogo tampoco

    dest = str(tmp_path / "out")
    result = write_master(project, dest, "album")
    assert result.ok, result.message
    assert result.cdtext_path == ""
    assert not os.path.exists(str(tmp_path / "out" / "album.cdt"))
    with open(result.cue_path, encoding="latin-1") as f:
        assert "CDTEXTFILE" not in f.read()


def test_corrupting_the_cdt_file_is_caught_by_read_strict(tmp_path):
    p1 = str(tmp_path / "01.wav")
    _wav(p1, 400, 1)
    t1 = _track(1, p1, isrc=ISRC_1, performer="Artist")
    project = _project([t1], album_title="Album", performer="Artist")

    dest = str(tmp_path / "out")
    result = write_master(project, dest, "album")
    assert result.ok, result.message

    with open(result.cdtext_path, "r+b") as f:
        f.seek(5)
        byte = f.read(1)
        f.seek(5)
        f.write(bytes([byte[0] ^ 0xFF]))

    with pytest.raises(BinCueStructureError):
        reader.read_strict(result.cue_path)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
