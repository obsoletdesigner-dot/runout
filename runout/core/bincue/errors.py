"""Familia de excepciones del lector estricto (ver reader.py).

Vive en su propio módulo, sin más dependencias, porque tanto `cue.py` (la
comprobación anti-path-traversal de FILE) como `reader.py` (las demás fases)
necesitan lanzarlas, y `reader.py` ya depende de `cue.py` para el parseo.
"""
from __future__ import annotations


class BinCueError(Exception):
    """Base; nunca se lanza directamente."""


class BinCuePathError(BinCueError):
    """Fase 1: la directiva FILE no es un nombre de archivo seguro. Aborto duro."""


class BinCueStructureError(BinCueError):
    """Fase 2: .bin truncado/corrupto, o INDEX fuera de orden o de rango. Aborto duro."""


class BinCueChecksumMismatch(BinCueError):
    """Fase 3: hay un hash y no coincide. Bloqueo duro, sin posibilidad de bypass."""

    def __init__(self, expected: str, actual: str):
        super().__init__("MD5 mismatch: expected %s, got %s" % (expected, actual))
        self.expected = expected
        self.actual = actual


class BinCueUnverified(BinCueError):
    """Fase 3: no hay ningún hash contra el que comprobar.

    NO es un error duro: la UI debe capturarlo específicamente, mostrar un
    diálogo de confirmación bloqueante, y solo entonces reintentar con
    allow_unverified=True. El creador nunca pasa allow_unverified=True, así
    que esta rama solo es alcanzable al abrir un .cue de terceros.
    """
