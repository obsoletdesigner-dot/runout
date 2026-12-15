"""Pruebas del generador de paquetes CD-Text (core/bincue/cdtext.py).

Ver docs/cdtext_spec.md para la derivación de cada byte comprobado aquí.
"""
from __future__ import annotations

from runout.core.bincue import cdtext
from runout.core.bincue.model import BinCueProject, BinCueTrack


def _track(number, **kw) -> BinCueTrack:
    return BinCueTrack(number=number, source_path="x", **kw)


def test_pack_crc_matches_the_worked_example_from_libburn():
    # "88 00 23 00 | 01 0e 00 3f 02 12 00 00 00 00 00 00 | 12 00" (docs/cdtext_spec.md §1)
    header_and_payload = bytes.fromhex("88002300" "010e003f0212000000000000")
    assert cdtext.pack_crc(header_and_payload) == bytes.fromhex("1200")


def test_a_short_field_fits_in_one_pack_with_char_pos_zero():
    project = BinCueProject(tracks=[_track(1, title="Hi")], album_title="Album")
    result = cdtext.build_cdtext(project)
    assert result.packs is not None and result.warning == ""

    title_packs = [result.packs[i:i + 18] for i in range(0, len(result.packs), 18)
                   if result.packs[i] == cdtext.PACK_TITLE]
    assert len(title_packs) == 2   # pista 0 (álbum) + pista 1
    album_pack, track_pack = title_packs
    assert album_pack[1] == 0 and album_pack[3] == 0x00           # pista 0, char_pos 0
    assert album_pack[4:4 + 6] == b"Album\x00"
    assert track_pack[1] == 1 and track_pack[3] == 0x00
    assert track_pack[4:4 + 3] == b"Hi\x00"


def test_a_field_spanning_two_packs_sets_char_pos_to_the_continuation_sentinel():
    # 15 caracteres + NUL = 16 bytes: no cabe en un paquete de 12, necesita 2.
    long_title = "A" * 15
    project = BinCueProject(tracks=[_track(1, title=long_title)], album_title="")
    result = cdtext.build_cdtext(project)
    assert result.packs is not None

    track_packs = [result.packs[i:i + 18] for i in range(0, len(result.packs), 18)
                   if result.packs[i] == cdtext.PACK_TITLE and result.packs[i + 1] == 1]
    assert len(track_packs) == 2
    first, second = track_packs
    assert first[3] == 0x00                          # empieza un campo nuevo
    assert first[4:16] == long_title[:12].encode("latin-1")
    assert second[3] == 0x0F                         # pura continuación
    assert second[4:8] == (long_title[12:] + "\x00").encode("latin-1")   # "AAA\x00"
    assert second[8:16] == b"\x00" * 8                # relleno hasta el borde del paquete


def test_nothing_active_produces_no_packs_and_no_warning():
    project = BinCueProject(tracks=[_track(1)])
    result = cdtext.build_cdtext(project)
    assert result.packs is None
    assert result.warning == ""


def test_a_disc_that_does_not_fit_one_block_is_skipped_with_a_warning():
    tracks = [_track(i + 1, title="A Fairly Long Track Title Number %d" % (i + 1),
                     performer="Some Performer Name", isrc="USABC25%05d" % (i + 1))
             for i in range(90)]
    project = BinCueProject(tracks=tracks, album_title="Album", performer="Artist")
    result = cdtext.build_cdtext(project)
    assert result.packs is None
    assert "does not fit" in result.warning


def test_size_information_block_layout_matches_the_spec():
    project = BinCueProject(tracks=[_track(1, title="A"), _track(2, title="B")],
                            album_title="Album")
    result = cdtext.build_cdtext(project)
    size_packs = [result.packs[i:i + 18] for i in range(0, len(result.packs), 18)
                 if result.packs[i] == cdtext.PACK_SIZE_INFO]
    assert len(size_packs) == 3
    p0, p1, p2 = size_packs
    assert [p0[1], p1[1], p2[1]] == [0, 1, 2]        # "pista" 0/1/2, no pistas reales

    # paquete 0: char_code=0x00, primera pista=1, última pista=2, copy_protect=0x00,
    # recuentos de paquetes 0x80-0x87 (solo 0x80/Title tiene datos: álbum+2 pistas = 3)
    assert p0[4] == 0x00 and p0[5] == 1 and p0[6] == 2 and p0[7] == 0x00
    assert p0[8] == 3          # 0x80 Title: 3 paquetes (álbum + 2 pistas, cada uno de 1)
    assert p0[9:16] == b"\x00" * 7   # 0x81-0x87 sin uso

    # paquete 1: recuentos 0x88-0x8E (todos a 0, no se generan), byte 7 = 3 (fijo),
    # luego la última secuencia del bloque 0 (3 paquetes de título + estos 3 = seq 5)
    assert p1[4:11] == b"\x00" * 7
    assert p1[11] == 3
    assert p1[12] == 5          # hiseq = total_packs(6) - 1

    # paquete 2: última secuencia de los bloques 4-7 (sin uso) + código de idioma
    # por bloque (0x09 = inglés en el bloque 0, el resto a 0)
    assert p2[4:8] == b"\x00" * 4
    assert p2[8] == 0x09
    assert p2[9:16] == b"\x00" * 7


def test_every_pack_has_a_valid_crc():
    project = BinCueProject(tracks=[_track(1, title="Track One", performer="Artist",
                                           isrc="USABC2500001")],
                            album_title="Album", performer="Artist", catalog="012345678905")
    result = cdtext.build_cdtext(project)
    for i in range(0, len(result.packs), 18):
        pack = result.packs[i:i + 18]
        assert cdtext.pack_crc(pack[:16]) == pack[16:]
