"""Extrae una pista de un DDP como un .wav independiente.

El PCM crudo se copia tal cual (nunca se decodifica ni se recomprime): solo se
envuelve en una cabecera WAV estándar. El ISRC se escribe después con el
`WavHandler` que ya usa el resto de Runout, así que pasa por la misma
verificación de huella SHA-256 antes de aceptarse.
"""
from __future__ import annotations

import os
import re
import struct

from ..formats.base import COPY_BLOCK
from ..formats.wav import WavHandler
from ..model import TrackMetadata
from .model import BITS_PER_SAMPLE, BYTES_PER_FRAME, CHANNELS, DdpImage, DdpTrack, SAMPLE_RATE

_UNSAFE_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def suggested_filename(track: DdpTrack) -> str:
    """p.ej. "01 - Noche De Flexo.wav", o "01.wav" si la pista no tiene título."""
    if not track.title:
        return "%02d.wav" % track.number
    safe = _UNSAFE_CHARS.sub("", track.title).strip()
    return "%02d - %s.wav" % (track.number, safe) if safe else "%02d.wav" % track.number


def _write_wav_header(f, data_size: int) -> None:
    block_align = CHANNELS * BITS_PER_SAMPLE // 8
    byte_rate = SAMPLE_RATE * block_align
    f.write(struct.pack("<4sI4s", b"RIFF", 36 + data_size, b"WAVE"))
    f.write(struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, CHANNELS, SAMPLE_RATE,
                        byte_rate, block_align, BITS_PER_SAMPLE))
    f.write(struct.pack("<4sI", b"data", data_size))


def extract_track_wav(image: DdpImage, track: DdpTrack, dest_path: str) -> None:
    """Escribe `dest_path` con el audio de `track` y, si tiene, su ISRC."""
    start = track.start_frame * BYTES_PER_FRAME
    length = track.length_frames * BYTES_PER_FRAME
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    with open(image.audio_file, "rb") as src, open(dest_path, "wb") as out:
        _write_wav_header(out, length)
        src.seek(start)
        remaining = length
        while remaining > 0:
            block = src.read(min(COPY_BLOCK, remaining))
            if not block:
                raise OSError("%s: unexpected end of file while extracting track %d"
                              % (image.audio_file, track.number))
            out.write(block)
            remaining -= len(block)

    values = {}
    if track.isrc:
        values["isrc"] = track.isrc
    if track.title:
        values["title"] = track.title
    if image.album_title:
        values["album"] = image.album_title
    if track.performer or image.performer:
        values["artist"] = track.performer or image.performer
    if values:
        result = WavHandler().save(dest_path, TrackMetadata(values), dest=dest_path, write_log=False)
        if not result.ok:
            raise OSError(result.message)
