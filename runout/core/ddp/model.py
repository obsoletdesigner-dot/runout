"""Modelo de datos de una imagen DDP (a nivel de disco, no de archivo)."""
from __future__ import annotations

from dataclasses import dataclass, field

FRAMES_PER_SEC = 75                       # frames de CD por segundo (Red Book)
BYTES_PER_FRAME = 2352                    # 588 muestras estéreo de 16 bits = 2352 bytes
SAMPLE_RATE = 44100
CHANNELS = 2
BITS_PER_SAMPLE = 16


def frame_to_mmssff(frame: int) -> str:
    mm, rem = divmod(frame, FRAMES_PER_SEC * 60)
    ss, ff = divmod(rem, FRAMES_PER_SEC)
    return "%02d:%02d:%02d" % (mm, ss, ff)


@dataclass
class DdpTrack:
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
class DdpImage:
    """Resultado de leer una carpeta DDP."""
    path: str
    ddp_version: str = ""
    tool: str = ""
    catalog: str = ""
    album_title: str = ""
    performer: str = ""        # intérprete del disco
    audio_file: str = ""       # ruta absoluta al archivo de PCM crudo
    audio_frames: int = 0      # longitud total del audio, en frames de CD
    tracks: list[DdpTrack] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
