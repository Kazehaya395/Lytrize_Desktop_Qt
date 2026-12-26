#!/usr/bin/env python3
"""
Lytrize Analytics Desktop: Unified Release Version, Changelog & README Bumper.

Updates version strings, release dates, installer filenames, SHA-256 checksums,
download URLs, website Release Changelog and README.md in one command so you
never have to manually edit HTML, JS, CSS, packaging manifests or docs.

Zero external dependencies (Python 3.11+ standard library only). Works on Windows & Linux.

Changelog auto-detection:
    Place a CHANGELOG.md (or changelog.md / CHANGELOG.txt) in your repo root
    (or website root) with either:
      1. Versioned sections:
             ## v2.1.0 (January 2027)
             - Added DuckDB Parquet partition pruning.
             - Added dark-mode print themes for offline HTML exports.
      2. Or plain bullets (for the current release only):
             - Added DuckDB Parquet partition pruning.
             - Added dark-mode print themes for offline HTML exports.

    The script automatically finds that root changelog file, copies the release
    bullets, prepends them to website/assets/js/site-config.js (preserving older
    releases below it) and mirrors them into README.md.

Examples:
    # Preview every change without modifying any files
    python scripts/bump_release.py 2.1.0 --website-dir ../lytrize_website --dry-run

    # Auto-read v2.1.0 notes from root CHANGELOG.md and update app + website
    python scripts/bump_release.py 2.1.0 --app-dir . --website-dir ../lytrize_website

    # Auto-read root CHANGELOG.md + auto-compute SHA-256 & URLs from built installers
    python scripts/bump_release.py 2.1.0 \\
        --app-dir . \\
        --website-dir ../lytrize_website \\
        --win-file dist/Lytrize-Setup-2.1.0.exe \\
        --deb-file build/lytrize-desktop_2.1.0_amd64.deb \\
        --rpm-file build/lytrize_desktop-2.1.0-1.x86_64.rpm
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Callable

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
DEFAULT_REPO_URL = "https://github.com/Kazehaya395/lytrize_desktop"
ROOT_CHANGELOG_CANDIDATES = ("CHANGELOG.md", "changelog.md", "CHANGELOG.txt", "changelog.txt")

# Matches headings like:
#   ## v2.1.0 (January 2027)
#   ## [2.1.0] - January 2027
#   ## 2.1.0 - 2027-01-15
#   ### v2.1.0
VERSION_HEADING_RE = re.compile(
    r"^#{2,3}\s+\[?v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)\]?"
    r"(?:\s*(?:\(([^)]+)\)|[-–:]\s*(.+?)))?\s*$"
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def filename_from_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    name = Path(urllib.parse.unquote(parsed.path)).name
    return name


def sha256_url(url: str, timeout: int = 120) -> str:
    """Stream-download a remote release asset (e.g. GitHub Release URL) and return its SHA-256 hex digest."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Lytrize-Release-Bumper/1.0"},
    )
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def find_root_changelog(
    explicit_path: Path | None,
    app_dir: Path | None,
    website_dir: Path | None,
) -> Path | None:
    if explicit_path is not None:
        if not explicit_path.is_file():
            raise FileNotFoundError(f"Changelog file not found: {explicit_path}")
        return explicit_path

    search_dirs: list[Path] = []
    for d in (app_dir, website_dir, Path.cwd()):
        if d is not None and d not in search_dirs:
            search_dirs.append(d)

    for base in search_dirs:
        for name in ROOT_CHANGELOG_CANDIDATES:
            candidate = base / name
            if candidate.is_file():
                return candidate
    return None


def _clean_bullet_line(raw: str) -> str:
    line = raw.strip()
    if not line or line.startswith("#") or line.startswith("<!--"):
        return ""
    # Strip leading markdown bullet markers (- , * , • , 1. )
    return re.sub(r"^(?:[-*•]|\d+\.)\s+", "", line).strip()


def parse_changelog_file(path: Path) -> list[dict[str, object]]:
    """
    Parse a root CHANGELOG.md file into structured release entries:
        [{"version": "2.1.0", "date": "January 2027", "highlights": [...]}, ...]
    If the file has no version headings, returns a single entry with version=None
    containing all bullet lines.
    """
    text = path.read_text(encoding="utf-8")
    sections: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    unscoped_bullets: list[str] = []

    for raw in text.splitlines():
        m = VERSION_HEADING_RE.match(raw.strip())
        if m:
            ver = m.group(1).strip()
            date_str = (m.group(2) or m.group(3) or "").strip()
            current = {"version": ver, "date": date_str, "highlights": []}
            sections.append(current)
            continue

        bullet = _clean_bullet_line(raw)
        if not bullet:
            continue
        if current is not None:
            current["highlights"].append(bullet)  # type: ignore[union-attr]
        else:
            unscoped_bullets.append(bullet)

    if sections:
        return sections
    if unscoped_bullets:
        return [{"version": None, "date": "", "highlights": unscoped_bullets}]
    return []


def resolve_release_notes(
    *,
    version: str,
    explicit_date: str | None,
    cli_highlights: list[str],
    changelog_path: Path | None,
    sync_all_changelog: bool,
) -> tuple[str, list[str], list[dict[str, object]] | None]:
    """
    Returns (release_date, current_version_highlights, full_changelog_entries_or_None).
    """
    date_from_changelog = ""
    highlights_from_file: list[str] = []
    all_entries: list[dict[str, object]] | None = None

    if changelog_path is not None:
        parsed = parse_changelog_file(changelog_path)
        if parsed:
            # 1. Exact version match in multi-version CHANGELOG.md
            matched = next((e for e in parsed if e["version"] == version), None)
            if matched is not None:
                highlights_from_file = list(matched["highlights"])  # type: ignore[arg-type]
                date_from_changelog = str(matched["date"] or "")
            # 2. Plain bullet list (no version headings in file)
            elif len(parsed) == 1 and parsed[0]["version"] is None:
                highlights_from_file = list(parsed[0]["highlights"])  # type: ignore[arg-type]

            if sync_all_changelog and all(e["version"] for e in parsed):
                all_entries = parsed

    final_date = explicit_date or date_from_changelog or datetime.now().strftime("%B %Y")
    combined_highlights = highlights_from_file + [h.strip() for h in cli_highlights if h.strip()]
    return final_date, combined_highlights, all_entries


def apply_file_update(
    path: Path,
    transform: Callable[[str], str],
    *,
    dry_run: bool,
    changes: list[str],
    label: str | None = None,
) -> bool:
    if not path.is_file():
        return False
    original = path.read_text(encoding="utf-8")
    updated = transform(original)
    if updated == original:
        return False
    display = label or str(path)
    if dry_run:
        changes.append(f"[DRY-RUN] would update {display}")
    else:
        path.write_text(updated, encoding="utf-8", newline="\n")
        changes.append(f"[UPDATED] {display}")
    return True


def _replace_once(text: str, pattern: str, repl: str, flags: int = 0) -> str:
    return re.sub(pattern, repl, text, count=1, flags=flags)


def _update_readme(
    text: str,
    version: str,
    release_date: str,
    highlights: list[str],
) -> str:
    # 1. Update "## Highlights (vX.Y.Z)" heading
    out = re.sub(
        r"(^##\s+Highlights\s*\(v)[^)]+(\))",
        rf"\g<1>{version}\g<2>",
        text,
        flags=re.MULTILINE,
    )

    # 2. If highlights are provided, insert or update a managed "What's New" block
    #    right above "## Highlights (vX.Y.Z)" so README.md always mirrors the latest release notes.
    if highlights:
        start_marker = "<!-- LYTRIZE_RELEASE_NOTES_START -->"
        end_marker = "<!-- LYTRIZE_RELEASE_NOTES_END -->"
        bullets = "\n".join(f"- {item}" for item in highlights)
        block = (
            f"{start_marker}\n"
            f"## What's New in v{version} ({release_date})\n\n"
            f"{bullets}\n"
            f"{end_marker}"
        )
        marker_pat = re.compile(
            re.escape(start_marker) + r".*?" + re.escape(end_marker),
            re.DOTALL,
        )
        if marker_pat.search(out):
            out = marker_pat.sub(lambda _: block, out, count=1)
        else:
            hl_match = re.search(r"^##\s+Highlights\b", out, flags=re.MULTILINE)
            if hl_match:
                idx = hl_match.start()
                out = out[:idx] + block + "\n\n" + out[idx:]
            else:
                out = out.rstrip() + "\n\n" + block + "\n"
    return out


def update_app_repo(
    app_dir: Path,
    version: str,
    release_date: str,
    highlights: list[str],
    *,
    dry_run: bool,
    changes: list[str],
) -> None:
    # 1. pyproject.toml (only top-level project version, never dependency bounds like msal<2.0.0)
    apply_file_update(
        app_dir / "pyproject.toml",
        lambda s: _replace_once(
            s,
            r'(^version\s*=\s*")[^"]+(")',
            rf"\g<1>{version}\g<2>",
            flags=re.MULTILINE,
        ),
        dry_run=dry_run,
        changes=changes,
        label="pyproject.toml",
    )

    # 2. backend/config.py
    apply_file_update(
        app_dir / "backend/config.py",
        lambda s: _replace_once(
            s,
            r'(^APP_VERSION\s*=\s*")[^"]+(")',
            rf"\g<1>{version}\g<2>",
            flags=re.MULTILINE,
        ),
        dry_run=dry_run,
        changes=changes,
        label="backend/config.py",
    )

    # 3. backend/services/blueprint_service.py
    apply_file_update(
        app_dir / "backend/services/blueprint_service.py",
        lambda s: _replace_once(
            s,
            r'(^BLUEPRINT_APP_VERSION\s*=\s*")[^"]+(")',
            rf"\g<1>{version}\g<2>",
            flags=re.MULTILINE,
        ),
        dry_run=dry_run,
        changes=changes,
        label="backend/services/blueprint_service.py",
    )

    # 4. desktop/app.py
    apply_file_update(
        app_dir / "desktop/app.py",
        lambda s: _replace_once(
            s,
            r'(QApplication\.setApplicationVersion\(")[^"]+("\))',
            rf"\g<1>{version}\g<2>",
        ),
        dry_run=dry_run,
        changes=changes,
        label="desktop/app.py",
    )

    # 5. desktop/main_window.py (fallback string inside _read_app_version)
    apply_file_update(
        app_dir / "desktop/main_window.py",
        lambda s: _replace_once(
            s,
            r'(def _read_app_version\b[\s\S]{0,600}?return\s+"v)[^"]+(")',
            rf"\g<1>{version}\g<2>",
        ),
        dry_run=dry_run,
        changes=changes,
        label="desktop/main_window.py",
    )

    # 6. Lytrize.iss (Inno Setup default AppVersion)
    apply_file_update(
        app_dir / "Lytrize.iss",
        lambda s: re.sub(
            r'(#define\s+AppVersion\s+")[^"]+(")',
            rf"\g<1>{version}\g<2>",
            re.sub(
                r"(/DAppVersion=)[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?",
                rf"\g<1>{version}",
                s,
            ),
        ),
        dry_run=dry_run,
        changes=changes,
        label="Lytrize.iss",
    )

    # 7. packaging/deb/DEBIAN/control (Version: line only; never touch Replaces/Conflicts << 2.0.0)
    apply_file_update(
        app_dir / "packaging/deb/DEBIAN/control",
        lambda s: _replace_once(
            s,
            r"(^Version:\s*)\S+",
            rf"\g<1>{version}",
            flags=re.MULTILINE,
        ),
        dry_run=dry_run,
        changes=changes,
        label="packaging/deb/DEBIAN/control",
    )

    # 8. rpm_packaging/lytrize.spec (Version fallback only; never touch Obsoletes < 2.0.0)
    apply_file_update(
        app_dir / "rpm_packaging/lytrize.spec",
        lambda s: _replace_once(
            s,
            r"(^Version:\s*%\{\?app_version\}%\{!\?app_version:)[^}]+(\})",
            rf"\g<1>{version}\g<2>",
            flags=re.MULTILINE,
        ),
        dry_run=dry_run,
        changes=changes,
        label="rpm_packaging/lytrize.spec",
    )

    # 9. README.md
    apply_file_update(
        app_dir / "README.md",
        lambda s: _update_readme(s, version, release_date, highlights),
        dry_run=dry_run,
        changes=changes,
        label="README.md",
    )

    # 10. Core docs headings & installer output filenames
    doc_heading_files = [
        "docs/USER_GUIDE.md",
        "docs/DEVELOPER_GUIDE.md",
        "docs/FORMULA_AND_METRICS_GUIDE.md",
    ]
    for rel in doc_heading_files:
        def _update_doc(s: str, rel_name: str = rel) -> str:
            out = re.sub(
                r"(^#\s+[^\n]+\(v)[^)]+(\))",
                rf"\g<1>{version}\g<2>",
                s,
                count=1,
                flags=re.MULTILINE,
            )
            if rel_name == "docs/DEVELOPER_GUIDE.md":
                out = re.sub(
                    r"(`lytrize_desktop`\s*\(`v)[^`]+(`)",
                    rf"\g<1>{version}\g<2>",
                    out,
                )
                out = re.sub(
                    r"Lytrize-Setup-[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?\.exe",
                    f"Lytrize-Setup-{version}.exe",
                    out,
                )
                out = re.sub(
                    r"lytrize[_-]desktop_[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?_amd64\.deb",
                    f"lytrize_desktop_{version}_amd64.deb",
                    out,
                )
                out = re.sub(
                    r"lytrize_desktop-[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?-1\.x86_64\.rpm",
                    f"lytrize_desktop-{version}-1.x86_64.rpm",
                    out,
                )
            elif rel_name == "docs/USER_GUIDE.md":
                out = re.sub(
                    r"(Lytrize v)[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(\s+includes built-in safeguards)",
                    rf"\g<1>{version}\g<2>",
                    out,
                )
            return out

        apply_file_update(
            app_dir / rel,
            _update_doc,
            dry_run=dry_run,
            changes=changes,
            label=rel,
        )


def _patch_download_block(
    js: str,
    block_key: str,
    *,
    filename: str,
    url: str | None,
    sha256: str | None,
) -> str:
    pat = re.compile(
        rf"(\b{re.escape(block_key)}\s*:\s*\{{)(.*?)(\n\s*\}})",
        re.DOTALL,
    )
    m = pat.search(js)
    if not m:
        return js
    body = m.group(2)
    body = re.sub(
        r'(filename\s*:\s*")[^"]*(")',
        rf"\g<1>{filename}\g<2>",
        body,
        count=1,
    )
    if url is not None:
        body = re.sub(
            r'(url\s*:\s*")[^"]*(")',
            rf"\g<1>{url}\g<2>",
            body,
            count=1,
        )
    if sha256 is not None:
        body = re.sub(
            r'(sha256\s*:\s*")[^"]*(")',
            rf"\g<1>{sha256}\g<2>",
            body,
            count=1,
        )
    if url:
        body = re.sub(
            r"(available\s*:\s*)(?:true|false)",
            r"\g<1>true",
            body,
            count=1,
        )
    return js[: m.start(2)] + body + js[m.end(2) :]


def _format_changelog_entry(
    version: str,
    release_date: str,
    highlights: list[str],
    *,
    tag: str = "Latest Release",
) -> str:
    lines = [
        "    {",
        f"      version: {json.dumps(version)},",
        f"      date: {json.dumps(release_date)},",
        f"      tag: {json.dumps(tag)},",
        "      highlights: [",
    ]
    for idx, h in enumerate(highlights):
        comma = "," if idx < len(highlights) - 1 else ""
        lines.append(f"        {json.dumps(h)}{comma}")
    lines.append("      ]")
    lines.append("    }")
    return "\n".join(lines)


def _update_site_config_js(
    js: str,
    *,
    version: str,
    release_date: str,
    win_filename: str,
    deb_filename: str,
    rpm_filename: str,
    win_url: str | None,
    deb_url: str | None,
    rpm_url: str | None,
    win_sha: str | None,
    deb_sha: str | None,
    rpm_sha: str | None,
    highlights: list[str],
    all_changelog_entries: list[dict[str, object]] | None = None,
) -> str:
    out = _replace_once(
        js,
        r'(^\s*version\s*:\s*")[^"]+(")',
        rf"\g<1>{version}\g<2>",
        flags=re.MULTILINE,
    )
    out = _replace_once(
        out,
        r'(^\s*releaseDate\s*:\s*")[^"]+(")',
        rf"\g<1>{release_date}\g<2>",
        flags=re.MULTILINE,
    )

    out = _patch_download_block(
        out, "windows", filename=win_filename, url=win_url, sha256=win_sha
    )
    out = _patch_download_block(
        out, "linuxDeb", filename=deb_filename, url=deb_url, sha256=deb_sha
    )
    out = _patch_download_block(
        out, "linuxRpm", filename=rpm_filename, url=rpm_url, sha256=rpm_sha
    )

    cl_pat = re.compile(r"(changelog\s*:\s*\[)(.*?)(\n\s*\],)", re.DOTALL)
    m = cl_pat.search(out)
    if not m:
        return out

    if all_changelog_entries:
        formatted = []
        for idx, entry in enumerate(all_changelog_entries):
            e_ver = str(entry["version"])
            e_date = str(entry["date"] or (release_date if e_ver == version else ""))
            e_hl = list(entry["highlights"])  # type: ignore[arg-type]
            formatted.append(
                _format_changelog_entry(
                    e_ver,
                    e_date,
                    e_hl,
                    tag="Latest Release" if idx == 0 else "",
                )
            )
        updated_body = "\n" + ",\n".join(formatted)
        out = out[: m.start(2)] + updated_body + out[m.end(2) :]
    elif highlights:
        existing_body = m.group(2)
        same_ver_pat = re.compile(
            r"\n\s*\{\s*\n\s*version:\s*"
            + re.escape(json.dumps(version))
            + r",.*?\n\s*\}",
            re.DOTALL,
        )
        new_entry = "\n" + _format_changelog_entry(
            version, release_date, highlights, tag="Latest Release"
        )
        if same_ver_pat.search(existing_body):
            updated_body = same_ver_pat.sub(lambda _: new_entry, existing_body, count=1)
        else:
            demoted = re.sub(
                r'tag:\s*"Latest Release"',
                'tag: ""',
                existing_body,
            )
            sep = "," if demoted.strip() else ""
            updated_body = new_entry + sep + demoted
        out = out[: m.start(2)] + updated_body + out[m.end(2) :]
    return out


def _update_downloads_html(
    html: str,
    *,
    version: str,
    release_date: str,
    win_filename: str,
    deb_filename: str,
    rpm_filename: str,
) -> str:
    out = re.sub(
        r"(<span\s+data-site-version>)[^<]+(</span>)",
        rf"\g<1>{version}\g<2>",
        html,
    )
    out = re.sub(
        r"(<strong\s+data-site-release-date>)[^<]+(</strong>)",
        rf"\g<1>{release_date}\g<2>",
        out,
    )
    out = re.sub(
        r"Lytrize-Setup-[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?\.exe",
        win_filename,
        out,
    )
    out = re.sub(
        r"lytrize[_-]desktop_[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?_amd64\.deb",
        deb_filename,
        out,
    )
    out = re.sub(
        r"lytrize_desktop-[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?-1\.x86_64\.rpm",
        rpm_filename,
        out,
    )
    return out


def update_website_dir(
    website_dir: Path,
    *,
    version: str,
    release_date: str,
    repo_url: str,
    win_file: Path | None,
    deb_file: Path | None,
    rpm_file: Path | None,
    win_url: str | None,
    deb_url: str | None,
    rpm_url: str | None,
    win_sha: str | None,
    deb_sha: str | None,
    rpm_sha: str | None,
    highlights: list[str],
    all_changelog_entries: list[dict[str, object]] | None,
    fetch_url_sha256: bool = True,
    git_push: bool = False,
    dry_run: bool,
    changes: list[str],
) -> None:
    def _resolve_asset(
        label: str,
        local_file: Path | None,
        url: str | None,
        sha: str | None,
        default_filename: str,
    ) -> tuple[str, str | None, str | None]:
        base_dl = f"{repo_url.rstrip('/')}/releases/download/v{version}"
        if local_file is not None:
            if not local_file.is_file():
                raise FileNotFoundError(f"{label} file not found: {local_file}")
            fname = local_file.name
            resolved_url = url or f"{base_dl}/{fname}"
            resolved_sha = sha or sha256_file(local_file)
            return fname, resolved_url, resolved_sha

        fname = filename_from_url(url) if url else default_filename
        if not fname:
            fname = default_filename
        resolved_sha = sha
        if url and not resolved_sha and fetch_url_sha256:
            if dry_run:
                changes.append(f"[DRY-RUN] would stream & compute SHA-256 for {label} from {url}")
            else:
                resolved_sha = sha256_url(url)
                changes.append(f"[SHA-256] {label} ({fname}): {resolved_sha}")
        return fname, url, resolved_sha

    win_filename, win_url, win_sha = _resolve_asset(
        "Windows (.exe)", win_file, win_url, win_sha, f"Lytrize-Setup-{version}.exe"
    )
    deb_filename, deb_url, deb_sha = _resolve_asset(
        "Debian (.deb)", deb_file, deb_url, deb_sha, f"lytrize-desktop_{version}_amd64.deb"
    )
    rpm_filename, rpm_url, rpm_sha = _resolve_asset(
        "RPM (.rpm)", rpm_file, rpm_url, rpm_sha, f"lytrize_desktop-{version}-1.x86_64.rpm"
    )

    site_cfg_path = website_dir / "assets/js/site-config.js"
    apply_file_update(
        site_cfg_path,
        lambda s: _update_site_config_js(
            s,
            version=version,
            release_date=release_date,
            win_filename=win_filename,
            deb_filename=deb_filename,
            rpm_filename=rpm_filename,
            win_url=win_url,
            deb_url=deb_url,
            rpm_url=rpm_url,
            win_sha=win_sha,
            deb_sha=deb_sha,
            rpm_sha=rpm_sha,
            highlights=highlights,
            all_changelog_entries=all_changelog_entries,
        ),
        dry_run=dry_run,
        changes=changes,
        label="website/assets/js/site-config.js",
    )

    apply_file_update(
        website_dir / "downloads.html",
        lambda s: _update_downloads_html(
            s,
            version=version,
            release_date=release_date,
            win_filename=win_filename,
            deb_filename=deb_filename,
            rpm_filename=rpm_filename,
        ),
        dry_run=dry_run,
        changes=changes,
        label="website/downloads.html",
    )

    # Validate generated JS syntax automatically if Node.js is available
    if not dry_run and site_cfg_path.is_file() and shutil.which("node"):
        proc = subprocess.run(
            ["node", "--check", str(site_cfg_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"node --check failed on {site_cfg_path}:\n{proc.stderr.strip()}"
            )
        changes.append("[VERIFIED] node --check assets/js/site-config.js PASS")

    if git_push and not dry_run:
        if not (website_dir / ".git").exists():
            raise RuntimeError(f"--git-push requested, but {website_dir} is not a git repository.")
        subprocess.run(
            ["git", "add", "assets/js/site-config.js", "downloads.html"],
            cwd=str(website_dir),
            check=True,
        )
        diff_check = subprocess.run(
            ["git", "diff", "--cached", "--quiet"],
            cwd=str(website_dir),
        )
        if diff_check.returncode != 0:
            subprocess.run(
                ["git", "commit", "-m", f"Release v{version}"],
                cwd=str(website_dir),
                check=True,
            )
            subprocess.run(
                ["git", "push"],
                cwd=str(website_dir),
                check=True,
            )
            changes.append(f"[GIT-PUSH] committed & pushed website release v{version}")
        else:
            changes.append("[GIT-PUSH] no staged website changes to push")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Dynamically update Lytrize version, changelog (from root CHANGELOG.md), checksums and README.md in one command."
    )
    p.add_argument(
        "version",
        help="New semantic version without leading 'v', e.g. 2.1.0",
    )
    p.add_argument(
        "--date",
        default=None,
        help='Release date label shown on website & README (default: parsed from CHANGELOG.md heading or current "Month YYYY").',
    )
    p.add_argument(
        "--app-dir",
        type=Path,
        default=None,
        help="Path to lytrize_desktop repo root (auto-detected if pyproject.toml is in current directory).",
    )
    p.add_argument(
        "--website-dir",
        type=Path,
        default=None,
        help="Path to lytrize website folder containing downloads.html and assets/js/site-config.js.",
    )
    p.add_argument(
        "--changelog-file",
        "--notes-file",
        dest="changelog_file",
        type=Path,
        default=None,
        help="Path to changelog file (default: auto-detects CHANGELOG.md / changelog.md / CHANGELOG.txt in root).",
    )
    p.add_argument(
        "--sync-all-changelog",
        action="store_true",
        help="Rebuild the entire website changelog array from all versioned sections in CHANGELOG.md instead of prepending only the new version.",
    )
    p.add_argument(
        "--repo-url",
        default=DEFAULT_REPO_URL,
        help=f"GitHub repository URL used to construct direct download URLs (default: {DEFAULT_REPO_URL}).",
    )
    p.add_argument(
        "--highlight",
        action="append",
        default=[],
        help="Extra release note bullet (repeatable). Appended after bullets loaded from CHANGELOG.md.",
    )
    p.add_argument("--win-file", type=Path, default=None, help="Built Windows .exe installer (auto-computes SHA-256 & URL).")
    p.add_argument("--deb-file", type=Path, default=None, help="Built Debian .deb package (auto-computes SHA-256 & URL).")
    p.add_argument("--rpm-file", type=Path, default=None, help="Built Fedora/RHEL .rpm package (auto-computes SHA-256 & URL).")
    p.add_argument("--win-url", default=None, help="Direct GitHub Release URL for Windows .exe (auto-computes SHA-256).")
    p.add_argument("--deb-url", default=None, help="Direct GitHub Release URL for Debian .deb (auto-computes SHA-256).")
    p.add_argument("--rpm-url", default=None, help="Direct GitHub Release URL for Fedora/RHEL .rpm (auto-computes SHA-256).")
    p.add_argument(
        "--no-fetch-sha256",
        action="store_true",
        help="Do not download --*-url assets to compute SHA-256 automatically.",
    )
    p.add_argument(
        "--git-push",
        action="store_true",
        help="Automatically git add, commit and push updated website files after verification.",
    )
    p.add_argument("--win-sha256", default=None, help="Explicit Windows SHA-256 override.")
    p.add_argument("--deb-sha256", default=None, help="Explicit Debian SHA-256 override.")
    p.add_argument("--rpm-sha256", default=None, help="Explicit RPM SHA-256 override.")
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview which files would be updated without writing anything.",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    version = args.version.lstrip("vV").strip()
    if not SEMVER_RE.match(version):
        parser.error(f"Invalid version '{args.version}'. Expected SemVer like 2.1.0")

    app_dir: Path | None = args.app_dir
    if app_dir is None and (Path.cwd() / "pyproject.toml").is_file():
        app_dir = Path.cwd()

    website_dir: Path | None = args.website_dir
    if website_dir is None:
        if (Path.cwd() / "assets/js/site-config.js").is_file():
            website_dir = Path.cwd()
        elif app_dir is not None and (app_dir / "docs/website/assets/js/site-config.js").is_file():
            website_dir = app_dir / "docs/website"

    if app_dir is None and website_dir is None:
        parser.error("Provide --app-dir and/or --website-dir (or run inside the repo/website folder).")

    changelog_path = find_root_changelog(args.changelog_file, app_dir, website_dir)
    release_date, highlights, all_changelog_entries = resolve_release_notes(
        version=version,
        explicit_date=args.date,
        cli_highlights=args.highlight,
        changelog_path=changelog_path,
        sync_all_changelog=args.sync_all_changelog,
    )

    changes: list[str] = []
    if changelog_path is not None and highlights:
        changes.append(
            f"[CHANGELOG] loaded {len(highlights)} bullet(s) for v{version} from {changelog_path.name}"
        )

    if app_dir is not None:
        update_app_repo(
            app_dir,
            version,
            release_date,
            highlights,
            dry_run=args.dry_run,
            changes=changes,
        )

    if website_dir is not None:
        update_website_dir(
            website_dir,
            version=version,
            release_date=release_date,
            repo_url=args.repo_url,
            win_file=args.win_file,
            deb_file=args.deb_file,
            rpm_file=args.rpm_file,
            win_url=args.win_url,
            deb_url=args.deb_url,
            rpm_url=args.rpm_url,
            win_sha=args.win_sha256,
            deb_sha=args.deb_sha256,
            rpm_sha=args.rpm_sha256,
            highlights=highlights,
            all_changelog_entries=all_changelog_entries,
            fetch_url_sha256=not args.no_fetch_sha256,
            git_push=args.git_push,
            dry_run=args.dry_run,
            changes=changes,
        )

    if not changes:
        print(f"No changes needed (already at v{version}).")
    else:
        print(f"Lytrize release bump -> v{version} ({release_date})")
        for line in changes:
            print(" ", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())