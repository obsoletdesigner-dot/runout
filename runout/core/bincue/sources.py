"""Abstrae la fuente de audio de una pista (WAV o AIFF) detrás de una sola
interfaz: canales/frecuencia/bits ya comprobados, y un flujo de bytes PCM
little-endian listo para escribir en el .bin. El creador (writer.py) nunca
distingue el formato de origen: solo pide `open_source(path)`.
"""
from __future__ import annotations

import array
import os
import struct
from dataclasses import dataclass
from typing import Callable, Iterator

from ...i18n import tr
from .. import riff
from ..formats.base import COPY_BLOCK
from ..formats.id3file import _read_chunk, parse_aiff, read_comm
from ..redbook import BITS_PER_SAMPLE, CHANNELS, SAMPLE_RATE

_WAV_EXTS = (".wav", ".wave")
_AIFF_EXTS = (".aif", ".aiff", ".aifc")
_AIFC_NONE = b"NONE"   # tipo de compresión "sin comprimir" en un COMM de AIFC


class SourceFormatError(Exception):
    """El archivo de origen no es PCM 16-bit/44.1 kHz/estéreo: no se convierte, se rechaza."""


@dataclass
class SourceAudio:
    channels: int
    sample_rate: int
    bits_per_sample: int
    is_pcm: bool
    data_length: int                           # bytes, ya en little-endian
    stream: Callable[[], Iterator[bytes]]       # bloques PCM little-endian, listos para el .bin

    @property
    def is_red_book(self) -> bool:
        return (self.is_pcm and self.channels == CHANNELS and self.sample_rate == SAMPLE_RATE
                and self.bits_per_sample == BITS_PER_SAMPLE)


def open_source(path: str) -> SourceAudio:
    ext = os.path.splitext(path)[1].lower()
    if ext in _WAV_EXTS:
        audio = _open_wav(path)
    elif ext in _AIFF_EXTS:
        audio = _open_aiff(path)
    else:
        raise SourceFormatError(tr("%s: unsupported file type for a BIN/CUE master.") % path)
    if not audio.is_red_book:
        kind = tr("non-PCM") if not audio.is_pcm else ("%d-bit/%d Hz/%d ch"
                                                        % (audio.bits_per_sample, audio.sample_rate,
                                                           audio.channels))
        raise SourceFormatError(
            tr("%s is not 16-bit/44.1 kHz/stereo PCM (it is %s). Render the master to "
               "16-bit/44.1 kHz stereo PCM outside the app first.") % (path, kind))
    return audio


def _open_wav(path: str) -> SourceAudio:
    info = riff.parse(path)
    fmt = riff.read_fmt(path, info.fmt)
    data = info.data

    def stream() -> Iterator[bytes]:
        with open(path, "rb") as f:
            yield from riff.iter_chunk_payload(f, data)

    return SourceAudio(channels=fmt.channels, sample_rate=fmt.sample_rate,
                       bits_per_sample=fmt.bits_per_sample, is_pcm=fmt.is_pcm,
                       data_length=data.size, stream=stream)


def _open_aiff(path: str) -> SourceAudio:
    _, chunks, _ = parse_aiff(path)
    comm_chunk = next((c for c in chunks if c.cid == b"COMM"), None)
    ssnd_chunk = next((c for c in chunks if c.cid == b"SSND"), None)
    if comm_chunk is None or ssnd_chunk is None:
        raise SourceFormatError(tr("%s: missing COMM or SSND chunk.") % path)
    raw_comm = _read_chunk(path, comm_chunk)
    comm = read_comm(raw_comm)
    if comm is None:
        raise SourceFormatError(tr("%s: the COMM chunk could not be decoded.") % path)
    # AIFC lleva un tipo de compresión (4 bytes) después de los 18 fijos; "NONE" = PCM.
    is_pcm = len(raw_comm) <= 18 or raw_comm[18:22] == _AIFC_NONE

    ssnd_header = _read_chunk(path, ssnd_chunk)[:8] if ssnd_chunk.size >= 8 else b"\x00" * 8
    ssnd_offset = struct.unpack(">I", ssnd_header[0:4])[0] if len(ssnd_header) >= 4 else 0
    audio_offset = ssnd_chunk.data_offset + 8 + ssnd_offset
    audio_length = max(0, ssnd_chunk.size - 8 - ssnd_offset)

    def stream() -> Iterator[bytes]:
        with open(path, "rb") as f:
            f.seek(audio_offset)
            remaining = audio_length
            block_cap = COPY_BLOCK - (COPY_BLOCK % 2)   # bloque par: no partir una muestra
            while remaining > 0:
                block = f.read(min(block_cap, remaining))
                if not block:
                    raise SourceFormatError(
                        tr("%s: unexpected end of file while reading SSND.") % path)
                remaining -= len(block)
                samples = array.array("h")
                samples.frombytes(block)
                samples.byteswap()      # AIFF es big-endian; el .bin necesita little-endian
                yield samples.tobytes()

    return SourceAudio(channels=comm.channels, sample_rate=round(comm.sample_rate),
                       bits_per_sample=comm.bits_per_sample, is_pcm=is_pcm,
                       data_length=audio_length, stream=stream)
