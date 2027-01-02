#!/usr/bin/env python3
"""Update docs/website/assets/js/site-config.js from local binaries and a release-notes Markdown file.

Features:
- Computes streaming SHA-256 checksums for Windows (.exe), Debian/Ubuntu (.deb) and Fedora/RHEL (.rpm) installers.
- Auto-fills filename, direct GitHub Release download URL, sha256 and available=true in site-config.js.
- Parses a Markdown release notes file into changelog highlights.
- Same version -> replaces that changelog entry in place.
- New version  -> inserts at top as "Latest Release" and demotes older versions (rendered collapsed in <details> expanders).

Example:
    python3 scripts/update_website_release.py \
        --version 2.0.0 \
        --date "January 2027" \
        --win /path/to/Lytrize-Setup-2.0.0.exe \
        --deb /path/to/lytrize-desktop_2.0.0_amd64.deb \
        --rpm /path/to/lytrize_desktop-2.0.0-1.x86_64.rpm \
        --notes /path/to/RELEASE_NOTES_v2.0.0.md
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List, Optional

DEFAULT_CONFIG = Path("docs/website/assets/js/site-config.js")
DEFAULT_REPO_URL = "https://github.com/Kazehaya395/Lytrize_Desktop_Qt"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def parse_release_notes_md(md_path: Path, max_items: int = 12) -> List[str]:
    """Extract clean plain-text highlight bullets from a Markdown release notes file."""
    text = md_path.read_text(encoding="utf-8")
    # Prefer the "### Release Highlights" section when present
    m = re.search(r"###\s+Release Highlights\s*\n(.*?)(?:\n#{1,3}\s|\n---|\Z)", text, re.S | re.I)
    block = m.group(1) if m else text
    items: List[str] = []
    for line in block.splitlines():
        s = line.strip()
        if not s.startswith(("- ", "* ")):
            continue
        item = s[2:].strip()
        # Strip inline markdown bold/code wrappers for clean card bullets
        item = re.sub(r"\*\*(.*?)\*\*", r"\1", item)
        item = re.sub(r"`([^`]+)`", r"\1", item)
        if item:
            items.append(item)
        if len(items) >= max_items:
            break
    if not items:
        raise ValueError(f"No bullet highlights found in {md_path}")
    return items


def _js_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _replace_top_field(src: str, key: str, value: str) -> str:
    pattern = rf'^(\s*{re.escape(key)}:\s*)"[^"]*"(,?)$'
    new_src, count = re.subn(pattern, rf'\1{_js_str(value)}\2', src, count=1, flags=re.M)
    if count != 1:
        raise RuntimeError(f"Could not locate top-level field '{key}' in site-config.js")
    return new_src


def _replace_download_block(src: str, key: str, filename: str, url: str, sha256: str) -> str:
    pattern = rf'({re.escape(key)}:\s*\{{)(.*?)(\n\s*\}})'
    m = re.search(pattern, src, flags=re.S)
    if not m:
        raise RuntimeError(f"Could not locate downloads.{key} block in site-config.js")
    body = m.group(2)
    body = re.sub(r'(filename:\s*)"[^"]*"', rf'\1{_js_str(filename)}', body, count=1)
    body = re.sub(r'(url:\s*)"[^"]*"[^\n]*', rf'\1{_js_str(url)},', body, count=1)
    body = re.sub(r'(sha256:\s*)"[^"]*"[^\n]*', rf'\1{_js_str(sha256)},', body, count=1)
    body = re.sub(r'(available:\s*)(?:true|false)', r'\1true', body, count=1)
    return src[: m.start(2)] + body + src[m.end(2) :]


def _parse_existing_changelog(src: str) -> tuple[list[dict], int, int]:
    marker = "changelog:"
    idx = src.find(marker)
    if idx == -1:
        raise RuntimeError("Could not locate 'changelog:' in site-config.js")
    arr_start = src.find("[", idx)
    if arr_start == -1:
        raise RuntimeError("Could not locate changelog '[' in site-config.js")
    # Match balanced brackets
    depth = 0
    in_str = False
    esc = False
    arr_end = -1
    for i in range(arr_start, len(src)):
        ch = src[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                arr_end = i + 1
                break
    if arr_end == -1:
        raise RuntimeError("Unclosed changelog array in site-config.js")
    raw = src[arr_start:arr_end]
    # Quote unquoted JS object keys (version:, date:, tag:, highlights:) to parse as JSON
    json_like = re.sub(r'([{\s,])(version|date|tag|highlights|notesFile)\s*:', r'\1"\2":', raw)
    json_like = re.sub(r",\s*([}\]])", r"\1", json_like)
    entries = json.loads(json_like)
    return entries, arr_start, arr_end


def _format_changelog_js(entries: List[Dict]) -> str:
    lines = ["["]
    for i, entry in enumerate(entries):
        comma = "," if i < len(entries) - 1 else ""
        lines.append("    {")
        lines.append(f'      "version": {_js_str(entry["version"])},')
        lines.append(f'      "date": {_js_str(entry.get("date", ""))},')
        lines.append(f'      "tag": {_js_str(entry.get("tag", ""))},')
        lines.append('      "highlights": [')
        hl = entry.get("highlights", [])
        for j, h in enumerate(hl):
            hc = "," if j < len(hl) - 1 else ""
            lines.append(f"        {_js_str(h)}{hc}")
        lines.append("      ]")
        lines.append(f"    }}{comma}")
    lines.append("  ]")
    return "\n".join(lines)


def update_site_config(
    config_path: Path,
    version: str,
    date: str,
    repo_url: str,
    binaries: Dict[str, Optional[Path]],
    notes_path: Optional[Path],
    tag_name: Optional[str] = None,
) -> None:
    clean_ver = version.lstrip("v").strip()
    release_tag = tag_name or f"v{clean_ver}"
    repo = repo_url.rstrip("/")
    releases_url = f"{repo}/releases"

    src = config_path.read_text(encoding="utf-8")
    src = _replace_top_field(src, "version", clean_ver)
    src = _replace_top_field(src, "releaseDate", date)
    src = _replace_top_field(src, "releasesUrl", releases_url)

    for key, bin_path in binaries.items():
        if bin_path is None:
            continue
        if not bin_path.is_file():
            raise FileNotFoundError(f"Binary not found for {key}: {bin_path}")
        digest = sha256_file(bin_path)
        filename = bin_path.name
        dl_url = f"{repo}/releases/download/{release_tag}/{filename}"
        src = _replace_download_block(src, key, filename, dl_url, digest)
        print(f"Updated downloads.{key}: {filename} (sha256={digest[:16]}...)")

    if notes_path is not None:
        if not notes_path.is_file():
            raise FileNotFoundError(f"Release notes file not found: {notes_path}")
        highlights = parse_release_notes_md(notes_path)
        entries, arr_start, arr_end = _parse_existing_changelog(src)

        existing_idx = next(
            (i for i, e in enumerate(entries) if str(e.get("version", "")).lstrip("v") == clean_ver),
            None,
        )
        new_entry = {
            "version": clean_ver,
            "date": date,
            "tag": "Latest Release",
            "highlights": highlights,
        }
        if existing_idx is not None:
            entries[existing_idx] = new_entry
            if existing_idx != 0:
                entries.insert(0, entries.pop(existing_idx))
            print(f"Replaced changelog entry for v{clean_ver} ({len(highlights)} highlights).")
        else:
            for e in entries:
                if e.get("tag") == "Latest Release":
                    e["tag"] = ""
            entries.insert(0, new_entry)
            print(f"Prepended new changelog entry for v{clean_ver}; older versions moved to expander.")

        formatted = _format_changelog_js(entries)
        src = src[:arr_start] + formatted + src[arr_end:]

    config_path.write_text(src, encoding="utf-8")
    print(f"Saved {config_path}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Auto-update Lytrize website downloads & changelog.")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="Path to site-config.js")
    ap.add_argument("--version", required=True, help="Release version, e.g. 2.0.0 or v2.0.1")
    ap.add_argument("--date", required=True, help='Release date label, e.g. "January 2027"')
    ap.add_argument("--repo-url", default=DEFAULT_REPO_URL, help="GitHub repo URL hosting releases")
    ap.add_argument("--tag", default=None, help="GitHub release tag (defaults to v<version>)")
    ap.add_argument("--win", type=Path, default=None, help="Path to Windows .exe installer")
    ap.add_argument("--deb", type=Path, default=None, help="Path to Linux .deb package")
    ap.add_argument("--rpm", type=Path, default=None, help="Path to Linux .rpm package")
    ap.add_argument("--notes", type=Path, default=None, help="Path to RELEASE_NOTES_*.md file")
    args = ap.parse_args()

    update_site_config(
        config_path=args.config,
        version=args.version,
        date=args.date,
        repo_url=args.repo_url,
        binaries={"windows": args.win, "linuxDeb": args.deb, "linuxRpm": args.rpm},
        notes_path=args.notes,
        tag_name=args.tag,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
