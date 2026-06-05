"""Check the Flowseal GitHub repo for newer strategy bundles and update them.

We only touch zapret content (strategies / bin / lists). Custom strategies live
in ``custom_strategies/`` and are never overwritten. The installed version is
recorded in a marker file so we never offer the same update twice.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None  # type: ignore

REPO = "Flowseal/zapret-discord-youtube"
LATEST_API = "https://api.github.com/repos/" + REPO + "/releases/latest"
RELEASES_URL = "https://github.com/" + REPO + "/releases"

# Our own marker, written after a confirmed update. This is the source of truth
# for "what is installed" \u2014 the previous version compared against a file that
# was never written, so it always thought an update was available.
INSTALLED_MARKER = ".zapret_gui_version"
# Version files that some repo archives ship with (fallback only).
REPO_VERSION_FILES = ("version.txt", ".version", "version")


@dataclass
class ReleaseInfo:
    tag: str
    name: str
    zip_url: Optional[str]
    html_url: str


def _norm(tag: str) -> str:
    return (tag or "").strip().lstrip("vV").strip()


def local_version(zapret_dir: Path) -> str:
    """Return the installed strategy version, '' if unknown."""
    marker = zapret_dir / INSTALLED_MARKER
    if marker.exists():
        try:
            return marker.read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            pass
    for name in REPO_VERSION_FILES:
        for candidate in (zapret_dir / name, zapret_dir / ".service" / name):
            if candidate.exists():
                try:
                    return candidate.read_text(encoding="utf-8", errors="ignore").strip()
                except OSError:
                    pass
    return ""


def save_local_version(zapret_dir: Path, tag: str) -> None:
    """Record the installed version so we don't re-offer the same update."""
    try:
        (zapret_dir / INSTALLED_MARKER).write_text(_norm(tag), encoding="utf-8")
    except OSError:
        pass


def latest_release(timeout: float = 10.0) -> Optional[ReleaseInfo]:
    if requests is None:
        return None
    try:
        r = requests.get(
            LATEST_API,
            timeout=timeout,
            headers={"Accept": "application/vnd.github+json"},
        )
        r.raise_for_status()
        data = r.json()
    except Exception:
        return None
    zip_url = data.get("zipball_url")
    for asset in data.get("assets", []) or []:
        name = (asset.get("name") or "").lower()
        if name.endswith(".zip"):
            zip_url = asset.get("browser_download_url")
            break
    return ReleaseInfo(
        tag=data.get("tag_name", ""),
        name=data.get("name", data.get("tag_name", "")),
        zip_url=zip_url,
        html_url=data.get("html_url", RELEASES_URL),
    )


def update_available(zapret_dir: Path) -> Optional[ReleaseInfo]:
    """Return a release only if it differs from the installed version."""
    rel = latest_release()
    if rel is None or not rel.tag:
        return None
    cur = _norm(local_version(zapret_dir))
    if not cur:
        # Baseline unknown: the bundled strategies are current at build time.
        # Record this version silently so we never nag about the same release.
        save_local_version(zapret_dir, rel.tag)
        return None
    if _norm(rel.tag) == cur:
        return None
    return rel


def _common_root(names) -> str:
    """Return the single top-level folder shared by all entries, or ''.

    GitHub *source* zipballs nest everything under one folder (strip it), but
    release *asset* zips put bin/ lists/ *.bat at the root (don't strip).
    """
    norm = [n.replace("\\", "/") for n in names if n and not n.startswith("__MACOSX")]
    tops = {n.split("/")[0] for n in norm}
    if len(tops) == 1:
        only = next(iter(tops))
        if any(n.startswith(only + "/") for n in norm):
            return only + "/"
    return ""


def download_and_apply(rel: ReleaseInfo, zapret_dir: Path, timeout: float = 60.0, on_status=None) -> str:
    """Download the release zip and extract strategies/bin/lists in place."""
    if requests is None:
        return "\u041c\u043e\u0434\u0443\u043b\u044c requests \u043d\u0435 \u0443\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d."
    if not rel.zip_url:
        return "\u0423 \u0440\u0435\u043b\u0438\u0437\u0430 \u043d\u0435\u0442 zip-\u0430\u0440\u0445\u0438\u0432\u0430."
    if on_status:
        on_status("\u0417\u0430\u0433\u0440\u0443\u0437\u043a\u0430 " + (rel.tag or "zapret") + "...")
    try:
        r = requests.get(rel.zip_url, timeout=timeout)
        r.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        return "\u041e\u0448\u0438\u0431\u043a\u0430 \u0437\u0430\u0433\u0440\u0443\u0437\u043a\u0438: " + str(exc)

    protected = {"config.json", "custom_strategies", INSTALLED_MARKER}
    extracted = 0
    skipped = 0
    try:
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            names = zf.namelist()
            # GitHub zipball nests everything under a top folder \u2014 strip it.
            root = _common_root(names)
            for member in names:
                norm = member.replace("\\", "/")
                rel_path = norm[len(root):] if root and norm.startswith(root) else norm
                if not rel_path or member.endswith("/"):
                    continue
                top = rel_path.split("/")[0]
                if top in protected:
                    continue
                target = zapret_dir / rel_path
                # A locked/in-use file (e.g. winws.exe running, or held by
                # antivirus) must NOT crash the whole update \u2014 skip it and keep
                # going. Previously an OSError here escaped the worker thread
                # and PyQt6 aborted the entire app.
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as src, open(target, "wb") as dst:
                        dst.write(src.read())
                    extracted += 1
                except OSError:
                    skipped += 1
                    if on_status:
                        on_status("\u041f\u0440\u043e\u043f\u0443\u0449\u0435\u043d \u0437\u0430\u043d\u044f\u0442\u044b\u0439 \u0444\u0430\u0439\u043b: " + rel_path)
    except zipfile.BadZipFile:
        return "\u0421\u043a\u0430\u0447\u0430\u043d\u043d\u044b\u0439 \u0430\u0440\u0445\u0438\u0432 \u043f\u043e\u0432\u0440\u0435\u0436\u0434\u0451\u043d, \u043f\u043e\u043f\u0440\u043e\u0431\u0443\u0439\u0442\u0435 \u0435\u0449\u0451 \u0440\u0430\u0437."
    except Exception as exc:  # noqa: BLE001
        return "\u041e\u0448\u0438\u0431\u043a\u0430 \u0440\u0430\u0441\u043f\u0430\u043a\u043e\u0432\u043a\u0438: " + str(exc)

    # Convert the freshly extracted Flowseal .bat recipes into our own catalog,
    # then delete the .bat -- the app runs winws.exe straight from the catalog.
    try:
        from . import strategy_catalog
        strategy_catalog.rebuild_from_bats(zapret_dir, delete_bats=True)
    except Exception:
        pass

    # Record the version so the same update isn't offered again.
    save_local_version(zapret_dir, rel.tag)
    msg = (
        "\u041e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u043e \u0434\u043e "
        + rel.tag
        + ": \u0440\u0430\u0441\u043f\u0430\u043a\u043e\u0432\u0430\u043d\u043e "
        + str(extracted)
        + " \u0444\u0430\u0439\u043b\u043e\u0432."
    )
    if skipped:
        msg += (
            " \u041f\u0440\u043e\u043f\u0443\u0449\u0435\u043d\u043e "
            + str(skipped)
            + " \u0437\u0430\u043d\u044f\u0442\u044b\u0445 \u0444\u0430\u0439\u043b\u043e\u0432 (\u043e\u0441\u0442\u0430\u043d\u043e\u0432\u0438\u0442\u0435 \u0437\u0430\u0449\u0438\u0442\u0443 \u0438 \u043f\u043e\u0432\u0442\u043e\u0440\u0438\u0442\u0435)."
        )
    return msg
