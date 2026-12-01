"""Lectura de imágenes DDP (Disc Description Protocol).

Un DDP describe un CD entero como una carpeta: DDPID (identifica la herramienta/versión),
DDPMS (mapa de los demás archivos), PQDESCR (pistas, ISRC, puntos de índice en frames de
CD) y uno o varios archivos con el PCM crudo de todo el disco. Este paquete solo lee esos
archivos estructurales; el audio nunca se toca salvo al extraer una pista como WAV.
"""
from .model import DdpImage, DdpTrack
from .reader import read_ddp_image

__all__ = ["DdpImage", "DdpTrack", "read_ddp_image"]
