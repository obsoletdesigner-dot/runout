"""Generador de paquetes CD-TEXT (bloque binario opcional, referenciado desde
el .cue con CDTEXTFILE). Ver docs/cdtext_spec.md para la derivación completa
y las fuentes de cada byte: aquí solo se implementa lo que ese documento
describe, sin inventar nada nuevo.

Simplificación deliberada (ver docs/cdtext_spec.md, nota de la sección 7):
cada campo de texto se rellena hasta el siguiente múltiplo de 12 bytes, así
que un paquete nunca contiene el final de un campo y el principio de otro.
Esto es válido según el propio formato, solo algo menos compacto que el
empaquetado más eficiente posible.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import rules

PACK_TITLE = 0x80
PACK_PERFORMER = 0x81
PACK_SONGWRITER = 0x82
PACK_UPC_ISRC = 0x8E
PACK_SIZE_INFO = 0x8F

MAX_PACKS_PER_BLOCK = 256
_LANGUAGE_ENGLISH = 0x09   # ver docs/cdtext_spec.md §4: el .cue ya es siempre Latin-1


@dataclass
class CdTextResult:
    packs: bytes | None
    warning: str = ""


def pack_crc(header_and_payload: bytes) -> bytes:
    """CRC-16 (polinomio 0x1021, registro inicial 0, MSB-primero, sin reflexión)
    sobre los 16 bytes dados, resultado invertido, big-endian. Ver
    docs/cdtext_spec.md §3 (derivado del código fuente de libburn)."""
    crc = 0
    for byte in header_and_payload:
        crc ^= byte << 8
        for _ in range(8):
            crc <<= 1
            if crc & 0x10000:
                crc ^= 0x11021
            crc &= 0xFFFF
    residue = crc ^ 0xFFFF
    return bytes([(residue >> 8) & 0xFF, residue & 0xFF])


def _make_pack(pack_type: int, track_no: int, seq: int, char_pos: int, payload12: bytes) -> bytes:
    # byte 3 = (bloque << 4) | posición de carácter; solo usamos el bloque 0 (un único
    # idioma), así que el nibble alto siempre es 0 y no hace falta componerlo aparte.
    header = bytes([pack_type & 0xFF, track_no & 0xFF, seq & 0xFF, char_pos & 0xF])
    body = header + payload12.ljust(12, b"\x00")[:12]
    return body + pack_crc(body)


def _field_packs(pack_type: int, album_value: str, track_values: dict, start_seq: int) -> list:
    """Los paquetes de 18 bytes de un tipo: el texto de álbum (pista 0) seguido
    del de cada pista, en orden, con los números de secuencia a partir de
    `start_seq`."""
    items = [(0, album_value or "")] + [(n, track_values.get(n, "") or "")
                                        for n in sorted(track_values)]
    packs = []
    seq = start_seq
    for track_no, text in items:
        blob = text.encode("latin-1") + b"\x00"
        for offset in range(0, len(blob), 12):
            chunk = blob[offset:offset + 12]
            char_pos = 0 if offset == 0 else 0xF
            packs.append(_make_pack(pack_type, track_no, seq, char_pos, chunk))
            seq += 1
    return packs


def _is_active(album_value: str, track_values: dict) -> bool:
    return bool((album_value or "").strip()) or any((v or "").strip() for v in track_values.values())


def build_cdtext(project) -> CdTextResult:
    from ...i18n import tr

    kinds = [
        (PACK_TITLE, project.album_title, {t.number: t.title for t in project.tracks}),
        (PACK_PERFORMER, project.performer, {t.number: t.performer for t in project.tracks}),
        (PACK_SONGWRITER, project.songwriter, {t.number: t.songwriter for t in project.tracks}),
        (PACK_UPC_ISRC, rules.catalog_to_ean13(project.catalog) if project.catalog else "",
         {t.number: t.isrc for t in project.tracks}),
    ]

    all_packs: list = []
    pack_counts: dict = {}
    seq = 0
    for pack_type, album_value, track_values in kinds:
        if not _is_active(album_value, track_values):
            continue
        type_packs = _field_packs(pack_type, album_value, track_values, seq)
        all_packs.extend(type_packs)
        pack_counts[pack_type] = len(type_packs)
        seq += len(type_packs)

    if not all_packs:
        return CdTextResult(packs=None)

    # se comprueba ANTES de construir los paquetes Size Information (que no pueden
    # representar un recuento por tipo mayor que 255, al ser cada uno un solo byte):
    # si el texto solo ya no cabe en un bloque, no tiene sentido seguir construyendo.
    total = seq + 3
    if total > MAX_PACKS_PER_BLOCK:
        return CdTextResult(packs=None, warning=tr(
            "CD-Text does not fit in a single block (%d packs, maximum %d); it was skipped.")
            % (total, MAX_PACKS_PER_BLOCK))

    size_info_packs = _build_size_info_packs(project, pack_counts, seq)
    all_packs.extend(size_info_packs)
    return CdTextResult(packs=b"".join(all_packs))


# orden fijo en que aparecen los tipos dentro de los paquetes "Size Information"
_ALL_TYPES_ORDER = [0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87,
                    0x88, 0x89, 0x8A, 0x8B, 0x8C, 0x8D, 0x8E]


def _build_size_info_packs(project, pack_counts: dict, start_seq: int) -> list:
    first_track = project.tracks[0].number
    last_track = project.tracks[-1].number
    counts = [pack_counts.get(t, 0) for t in _ALL_TYPES_ORDER]   # 0x80..0x8E, 15 valores
    # nº de secuencia más alto alcanzado en el bloque 0, una vez incluidos estos 3
    # paquetes (ver docs/cdtext_spec.md §4: "última_secuencia - 1")
    hiseq_block0 = start_seq + 3 - 1

    payload0 = bytes([0x00, first_track & 0xFF, last_track & 0xFF, 0x00]) + bytes(counts[0:8])
    payload1 = bytes(counts[8:15]) + bytes([3, hiseq_block0 & 0xFF, 0, 0, 0])
    payload2 = bytes([0, 0, 0, 0]) + bytes([_LANGUAGE_ENGLISH] + [0] * 7)

    packs = []
    for i, payload in enumerate((payload0, payload1, payload2)):
        packs.append(_make_pack(PACK_SIZE_INFO, i, start_seq + i, 0 if i == 0 else 0xF, payload))
    return packs
