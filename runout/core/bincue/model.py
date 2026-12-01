"""Modelo de un proyecto BIN/CUE: pistas ya cargadas en la app + datos nuevos
(pausa y flags por pista) que no existen en TrackMetadata."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..redbook import FRAMES_PER_SEC, RedBookDisc, RedBookTrack

DEFAULT_PAUSE_FRAMES = 2 * FRAMES_PER_SEC   # 2 s entre pistas, salvo la primera


@dataclass
class BinCueTrack(RedBookTrack):
    source_path: str = ""
    songwriter: str = ""                   # de fields.py "composer": el más parecido que hay
    flags: frozenset = field(default_factory=frozenset)   # {"DCP"} en la v1
    # start_frame/index01_frame/end_frame (heredados) son SALIDAS aquí: layout_tracks()
    # los calcula a partir de la duración real de cada fuente más la pausa pedida; no hay
    # un campo "pause_frames" de entrada, se guarda como la posición de INDEX 01 relativa
    # al INDEX 00 (o al start_frame si no hay pausa), igual que haría un DDP real.


@dataclass
class BinCueProject(RedBookDisc):
    songwriter: str = ""
    tracks: list = field(default_factory=list)

    @classmethod
    def from_entries(cls, entries, pauses: dict | None = None,
                     flags: dict | None = None) -> "BinCueProject":
        """`entries` en el orden actual de la tabla Pistas (todas las filas sin error).

        `pauses`/`flags` son `{posición: valor}` (posición = índice en `entries`,
        0-based); una pista sin entrada en `pauses` usa `DEFAULT_PAUSE_FRAMES`
        (0 para la primera pista, que no lleva pre-gap físico por defecto).
        """
        pauses = pauses or {}
        flags = flags or {}
        tracks = []
        for i, e in enumerate(entries):
            m = e.pending
            default_pause = 0 if i == 0 else DEFAULT_PAUSE_FRAMES
            tracks.append(BinCueTrack(
                number=i + 1,
                isrc=m.isrc,
                title=m.title,
                performer=m.get("artist") or m.get("album_artist"),
                songwriter=m.get("composer"),
                source_path=e.path,
                flags=frozenset(flags.get(i, ())),
                index01_frame=pauses.get(i, default_pause),   # provisional: pause_frames hasta layout_tracks
            ))
        album_titles = {e.pending.get("album") for e in entries} - {""}
        performers = {e.pending.get("album_artist") or e.pending.get("artist") for e in entries} - {""}
        catalogs = {e.pending.get("barcode") for e in entries} - {""}
        songwriters = {e.pending.get("composer") for e in entries} - {""}
        return cls(
            album_title=next(iter(album_titles)) if len(album_titles) == 1 else "",
            performer=next(iter(performers)) if len(performers) == 1 else "",
            catalog=next(iter(catalogs)) if len(catalogs) == 1 else "",
            songwriter=next(iter(songwriters)) if len(songwriters) == 1 else "",
            tracks=tracks,
        )


def layout_tracks(tracks: list, lengths_frames: dict) -> None:
    """Calcula start_frame/index01_frame/end_frame de cada pista, en orden.

    `lengths_frames` es `{número_de_pista: frames}` (la duración real de la
    fuente, ya medida por `sources.open_source`). Antes de llamar a esto,
    `track.index01_frame` guarda provisionalmente los frames de pausa pedidos
    (ver `from_entries`); al terminar, pasa a ser la posición absoluta real.
    """
    pointer = 0
    for t in tracks:
        pause = t.index01_frame   # valor provisional puesto por from_entries
        start = pointer
        index01 = start + pause
        length = lengths_frames[t.number]
        t.start_frame = start
        t.index01_frame = index01
        t.end_frame = index01 + length
        pointer = t.end_frame
