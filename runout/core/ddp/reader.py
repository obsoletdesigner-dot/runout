"""Lee una carpeta DDP y construye un DdpImage. Nunca escribe nada."""
from __future__ import annotations

import os

from ...i18n import tr
from . import pq
from .model import BYTES_PER_FRAME, DdpImage, DdpTrack

STRUCTURAL_EXTS = (".pdf", ".md5", ".txt", ".ini")


class DdpError(Exception):
    """La carpeta no tiene pinta de ser una imagen DDP que podamos leer."""


def _find_ci(folder: str, name: str) -> str | None:
    """Busca `name` en `folder` sin distinguir mayúsculas/minúsculas."""
    target = name.lower()
    try:
        for entry in os.listdir(folder):
            if entry.lower() == target:
                return os.path.join(folder, entry)
    except OSError:
        pass
    return None


def _guess_audio_file(folder: str, known: set[str]) -> str | None:
    """El archivo más grande de la carpeta que no sea uno de los ya identificados."""
    best, best_size = None, -1
    try:
        entries = os.listdir(folder)
    except OSError:
        return None
    for entry in entries:
        if entry.lower() in known or entry.lower().endswith(STRUCTURAL_EXTS):
            continue
        full = os.path.join(folder, entry)
        if not os.path.isfile(full):
            continue
        size = os.path.getsize(full)
        if size > best_size:
            best, best_size = full, size
    return best


def read_ddp_image(folder: str) -> DdpImage:
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder):
        raise DdpError(tr("%s is not a folder.") % folder)

    image = DdpImage(path=folder)

    ddpid_path = _find_ci(folder, "DDPID")
    if ddpid_path:
        with open(ddpid_path, "rb") as f:
            image.ddp_version, image.tool = pq.parse_ddpid(f.read())
    else:
        image.warnings.append(tr("No DDPID file found; assuming DDP without checking the version."))

    known = {"ddpid", "ddpms", "pqdescr", "cdtext.bin"}
    pq_filename = None
    cdtext_filename = None
    audio_filename = None
    ddpms_path = _find_ci(folder, "DDPMS")
    if ddpms_path:
        with open(ddpms_path, "rb") as f:
            entries = pq.parse_ddpms(f.read())
        for entry in entries:
            known.add(entry.filename.lower())
            label = entry.label.upper()
            if "PQ" in label:
                pq_filename = entry.filename
            elif "CDTEXT" in label or entry.filename.lower().endswith(".bin"):
                cdtext_filename = entry.filename
        # lo que no sea ni PQ ni CDTEXT es el audio (cada DDP tiene exactamente un archivo de datos)
        audio_filename = next((e.filename for e in entries
                               if e.filename not in (pq_filename, cdtext_filename)), None)
    else:
        image.warnings.append(tr("No DDPMS file found; guessing file names instead."))

    pq_path = (os.path.join(folder, pq_filename) if pq_filename else None) or _find_ci(folder, "PQDESCR")
    if not pq_path or not os.path.isfile(pq_path):
        raise DdpError(tr("No PQDESCR file found: the track list cannot be read."))

    audio_path = (os.path.join(folder, audio_filename) if audio_filename else None)
    if not audio_path or not os.path.isfile(audio_path):
        audio_path = _guess_audio_file(folder, known)
    if not audio_path:
        raise DdpError(tr("No audio file found in the DDP."))
    image.audio_file = audio_path
    image.audio_frames = os.path.getsize(audio_path) // BYTES_PER_FRAME

    with open(pq_path, "rb") as f:
        records = pq.parse_pqdescr(f.read())
    _build_tracks(image, records)

    cdtext_path = (os.path.join(folder, cdtext_filename) if cdtext_filename else None) or \
        _find_ci(folder, "CDTEXT.BIN")
    if cdtext_path and os.path.isfile(cdtext_path):
        with open(cdtext_path, "rb") as f:
            _apply_cdtext(image, pq.parse_cdtext(f.read()))
    else:
        image.warnings.append(tr("No CDTEXT.BIN found: track and album titles are not available."))
    return image


def _apply_cdtext(image: DdpImage, cdtext: dict[int, list[str]]) -> None:
    titles = cdtext.get(pq.CDTEXT_TITLE, [])
    performers = cdtext.get(pq.CDTEXT_PERFORMER, [])
    if titles:
        image.album_title = titles[0]
    if performers:
        image.performer = performers[0]
    for track in image.tracks:
        if track.number < len(titles):
            track.title = titles[track.number]
        if track.number < len(performers):
            track.performer = performers[track.number]


def _build_tracks(image: DdpImage, records: list[pq.PqRecord]) -> None:
    by_track: dict[int, list[pq.PqRecord]] = {}
    lead_out_frame = 0
    for rec in records:
        if rec.is_lead_out:
            lead_out_frame = max(lead_out_frame, rec.frame)
            continue
        if rec.track_number == 0:
            continue  # pista 00 = lead-in, no es una pista real (Red Book)
        by_track.setdefault(rec.track_number, []).append(rec)

    numbers = sorted(by_track)
    tracks = []
    for number in numbers:
        recs = {r.index_code: r for r in by_track[number]}
        isrc = next((r.isrc for r in by_track[number] if r.isrc), "")
        index01 = recs.get("01")
        index00 = recs.get("00")
        if index01 is None:
            image.warnings.append(tr("Track %d has no index 01 in PQDESCR; skipped.") % number)
            continue
        start = index00.frame if index00 is not None else index01.frame
        tracks.append(DdpTrack(number=number, isrc=isrc, start_frame=start,
                                index01_frame=index01.frame))

    for i, track in enumerate(tracks):
        track.end_frame = tracks[i + 1].start_frame if i + 1 < len(tracks) else (
            lead_out_frame or image.audio_frames)
    image.tracks = tracks
    if not tracks:
        image.warnings.append(tr("No tracks could be read from PQDESCR."))
