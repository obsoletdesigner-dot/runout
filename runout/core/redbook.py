"""Constantes y modelo de dominio del Red Book (IEC 60908): CD-Audio.

Compartido entre el lector de DDP (``core/ddp/``) y el creador de BIN/CUE
(``core/bincue/``): ambos manejan el mismo disco virtual (pistas con posiciones
en frames, pausas, duración), solo que uno las lee de un PQDESCR y el otro las
calcula a partir de las pistas y pausas que pide el usuario.
"""
from __future__ import annotations

from dataclasses import dataclass, field

FRAMES_PER_SEC = 75                       # frames de CD por segundo (Red Book)
BYTES_PER_FRAME = 2352                    # 588 muestras estéreo de 16 bits = 2352 bytes
SAMPLE_RATE = 44100
CHANNELS = 2
BITS_PER_SAMPLE = 16

MIN_TRACK_FRAMES = 4 * FRAMES_PER_SEC      # 300 frames = 4 s
MAX_TRACKS = 99
MIN_PREGAP_FRAMES = 2 * FRAMES_PER_SEC     # 150 frames = 2 s (si hay pista oculta en el pre-gap)


def frame_to_mmssff(frame: int) -> str:
    mm, rem = divmod(frame, FRAMES_PER_SEC * 60)
    ss, ff = divmod(rem, FRAMES_PER_SEC)
    return "%02d:%02d:%02d" % (mm, ss, ff)


def mmssff_to_frame(mm: int, ss: int, ff: int) -> int:
    return (mm * 60 + ss) * FRAMES_PER_SEC + ff


# umbrales de overburn, calculados a partir de mmssff_to_frame (no a ojo)
OVERBURN_WARN_FRAMES = mmssff_to_frame(79, 59, 74) + 1      # > 79:59:74
OVERBURN_BLOCK_FRAMES = mmssff_to_frame(99, 59, 74) + 1     # > 99:59:74


@dataclass
class RedBookTrack:
    """Una pista virtual dentro del disco. Los frames son absolutos desde el inicio del audio."""
    number: int
    isrc: str = ""
    title: str = ""
    performer: str = ""        # vacío = igual que el intérprete del disco
    start_frame: int = 0       # primer índice de la pista (índice 00 si lo hay, si no índice 01)
    index01_frame: int = 0     # inicio real de la pista, después de la pausa
    end_frame: int = 0         # exclusivo: inicio de la siguiente pista, o el lead-out en la última

    @property
    def pause_frames(self) -> int:
        return max(0, self.index01_frame - self.start_frame)

    @property
    def length_frames(self) -> int:
        return max(0, self.end_frame - self.start_frame)


@dataclass
class RedBookDisc:
    """Un disco virtual: metadatos comunes + las pistas."""
    catalog: str = ""
    album_title: str = ""
    performer: str = ""        # intérprete del disco
    tracks: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
