"""Append-only source rules for shared drives. Each numbered file is a complete revision."""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import re
from uuid import uuid4

from PyQt6.QtCore import QLockFile

from .settings import AppSettings
from .source_profiles import decode_profile, encode_profile


def _root(settings):
    base = Path(settings.setup_folder) if settings.setup_folder else settings.config_path().parent
    return base / "VPM-oppsett"


def _encoded(settings):
    return encode_profile(settings.search_preferences, settings.capture_areas,
                          settings.capture_signatures, settings.edge_actions)


def _digest(data):
    return sha256(data.encode("utf-8")).hexdigest()


def versions(settings):
    folder = _root(settings)
    return sorted((int(p.stem) for p in folder.iterdir() if re.fullmatch(r"[0-9]{8}\.json", p.name)
                   and int(p.stem)), reverse=True)


def _read(settings, revision):
    path = _root(settings) / f"{revision:08d}.json"
    with path.open(encoding="utf-8") as stream:
        raw = stream.read(65537)
    try:
        prefs, areas, signatures, *extra = decode_profile(raw)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError(f"Ugyldig databaseoppsett i versjon {revision}.") from exc
    return replace(settings, search_preferences=prefs, capture_areas=areas,
                   capture_signatures=signatures, edge_actions=extra[0] if extra else {},
                   setup_revision=revision, setup_digest=_digest(raw))


def refresh_profile(settings):
    if not settings.setup_folder:
        return settings
    revisions = versions(settings)
    if not revisions or revisions[0] < settings.setup_revision:
        raise ValueError("Siste versjon mangler i fellesmappen.")
    latest = _read(settings, revisions[0])
    if (latest.setup_revision == settings.setup_revision and settings.setup_digest
            and latest.setup_digest != settings.setup_digest):
        raise ValueError("En lagret versjon er endret utenfor VPM.")
    return latest


def _append(settings, *, joining=False):
    folder = _root(settings)
    if joining or not settings.setup_folder:
        folder.mkdir(parents=True, exist_ok=True)
    else:
        folder.stat()  # Never recreate an unavailable share from a stale local copy.
    lock = QLockFile(str(folder / ".vpm.lock"))
    if not lock.tryLock(800):
        raise OSError("Kan ikke skrive i oppsettmappen. Kontroller tilgang eller prøv igjen.")
    try:
        revisions = versions(settings)
        latest = _read(settings, revisions[0]) if revisions else None
        if joining and latest:
            return latest
        if not joining and (settings.setup_revision != (revisions or [0])[0]
                            or latest and latest.setup_digest != settings.setup_digest):
            raise ValueError("Oppsettet er endret. Åpne søkevalgene på nytt før du lagrer.")
        raw = _encoded(settings)
        if latest and raw == _encoded(latest):
            return latest
        revision = (revisions or [0])[0] + 1
        if revision > 99999999:
            raise ValueError("Velg en ny oppsettmappe.")
        temporary = folder / f".{uuid4().hex}.tmp"
        try:
            with temporary.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.rename(folder / f"{revision:08d}.json")
        finally:
            temporary.unlink(missing_ok=True)
        return replace(settings, setup_revision=revision, setup_digest=_digest(raw))
    finally:
        lock.unlock()


def connect_folder(settings, path: str):
    path = path.strip()
    if path:
        expanded = Path(path).expanduser()
        if not expanded.is_absolute():
            raise ValueError("Bruk en fullstendig mappebane.")
        path = str(expanded.resolve())
    if settings.setup_folder == path:
        return refresh_profile(settings)
    if not settings.setup_folder and not settings.setup_revision:
        # Keep the original personal rules before the first switch to a group.
        _append(settings, joining=True)
    candidate = replace(settings, setup_folder=path, setup_revision=0, setup_digest="")
    if path and _root(candidate).is_dir():
        revisions = versions(candidate)
        if revisions:
            return _read(candidate, revisions[0])  # Also works on read-only shares.
    return _append(candidate, joining=True)


def save_profile(candidate: AppSettings):
    if not candidate.setup_folder and not candidate.setup_revision:
        previous = AppSettings.load()
        if not previous.setup_folder and not previous.setup_revision:
            start = _append(previous, joining=True)
            candidate = replace(candidate, setup_revision=start.setup_revision, setup_digest=start.setup_digest)
    saved = _append(candidate)
    try:
        saved.save(update_credentials=False)
    except OSError as exc:
        raise OSError("Versjonen er lagret, men lokal konfigurasjon kunne ikke oppdateres.") from exc
    return saved


def restore(settings, revision: int):
    target = _read(settings, revision) if revision else AppSettings()
    return save_profile(replace(settings, search_preferences=target.search_preferences,
                                capture_areas=target.capture_areas, capture_signatures=target.capture_signatures,
                                edge_actions=target.edge_actions))


def history(settings):
    from datetime import datetime

    if not settings.setup_revision:
        return {}
    options = {}
    for number in versions(settings):
        modified = (_root(settings) / f"{number:08d}.json").stat().st_mtime
        stamp = datetime.fromtimestamp(modified).strftime("%d.%m.%Y %H:%M")
        options[f"Versjon {number} · {stamp}"] = number
    return options
