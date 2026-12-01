"""Creador y lector estricto de imágenes máster BIN/CUE (Red Book / IEC 60908).

Ver docs/bin_cue_spec.md para la especificación completa. BIN/CUE se eligió en
vez de DDP (marca registrada de Doug Carson & Associates) por sus
implicaciones legales y técnicas.
"""
from .model import BinCueProject, BinCueTrack
from .reader import (BinCueChecksumMismatch, BinCueError, BinCuePathError, BinCueStructureError,
                     BinCueUnverified, read_strict)
from .writer import WriteResult, write_master

__all__ = ["BinCueProject", "BinCueTrack", "write_master", "WriteResult", "read_strict",
           "BinCueError", "BinCuePathError", "BinCueStructureError", "BinCueChecksumMismatch",
           "BinCueUnverified"]
