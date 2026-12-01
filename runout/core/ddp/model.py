"""Modelo de datos de una imagen DDP (a nivel de disco, no de archivo).

``DdpTrack``/``DdpImage`` son el ``RedBookTrack``/``RedBookDisc`` compartidos
(ver ``core/redbook.py``) más los campos propios de una imagen DDP leída de
carpeta (ruta, versión, herramienta, archivo de audio).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..redbook import (BITS_PER_SAMPLE, BYTES_PER_FRAME, CHANNELS, FRAMES_PER_SEC, SAMPLE_RATE,
                       RedBookDisc, RedBookTrack, frame_to_mmssff)

__all__ = ["BITS_PER_SAMPLE", "BYTES_PER_FRAME", "CHANNELS", "FRAMES_PER_SEC", "SAMPLE_RATE",
           "frame_to_mmssff", "DdpTrack", "DdpImage"]


class DdpTrack(RedBookTrack):
    """Sin campos propios: se mantiene como nombre público del paquete DDP."""


@dataclass
class DdpImage(RedBookDisc):
    """Resultado de leer una carpeta DDP."""
    path: str = ""
    ddp_version: str = ""
    tool: str = ""
    audio_file: str = ""       # ruta absoluta al archivo de PCM crudo
    audio_frames: int = 0      # longitud total del audio, en frames de CD
    tracks: list[DdpTrack] = field(default_factory=list)
