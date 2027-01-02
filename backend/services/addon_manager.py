"""Isolated optional add-on manager for Lytrize Desktop.

Keeps base Windows and Linux installers small while letting users enable
optional connectors (Snowflake, Databricks) with one click inside the app.

All add-on packages are installed into isolated per-addon folders under
``<lytrize_system_dir>/addons/<addon_id>/`` and added to ``sys.path`` on
activation. Nothing modifies the system Python or OS keyrings.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import pathlib
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Optional

from services.cloud_connectors.auth_store import get_lytrize_system_dir

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class AddonSpec:
    """Metadata for one optional Lytrize add-on pack."""

    addon_id: str
    display_name: str
    summary: str
    pip_packages: tuple[str, ...]
    check_modules: tuple[str, ...]
    size_hint: str
    category: str = "connector"


ADDON_CATALOG: dict[str, AddonSpec] = {
    "snowflake": AddonSpec(
        addon_id="snowflake",
        display_name="Snowflake Connector",
        summary="Official Apache-2.0 Snowflake Python driver with Arrow streaming.",
        pip_packages=("snowflake-connector-python>=3.12.0,<5.0.0", "pyarrow>=18.0.0"),
        check_modules=("snowflake.connector",),
        size_hint="~90 MB",
        category="connector",
    ),
    "databricks": AddonSpec(
        addon_id="databricks",
        display_name="Databricks SQL Connector",
        summary="Official Apache-2.0 Databricks SQL Warehouse driver with Arrow streaming.",
        pip_packages=("databricks-sql-connector>=3.0.0,<5.0.0", "pyarrow>=18.0.0"),
        check_modules=("databricks.sql",),
        size_hint="~85 MB",
        category="connector",
    ),
    "bigquery": AddonSpec(
        addon_id="bigquery",
        display_name="Google BigQuery Connector",
        summary="Official Apache-2.0 Google Cloud BigQuery driver with Arrow streaming.",
        pip_packages=("google-cloud-bigquery>=3.25.0,<5.0.0", "pyarrow>=18.0.0"),
        check_modules=("google.cloud.bigquery",),
        size_hint="~65 MB",
        category="connector",
    ),
}


def addons_root() -> pathlib.Path:
    """Return ``<lytrize_system_dir>/addons`` with owner-only permissions on POSIX."""
    root = get_lytrize_system_dir() / "addons"
    root.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(root, 0o700)
        except OSError:
            pass
    return root


def addon_dir(addon_id: str) -> pathlib.Path:
    """Return the isolated site-packages target directory for ``addon_id``."""
    clean = str(addon_id or "").strip().lower()
    if clean not in ADDON_CATALOG:
        raise ValueError(f"Unknown add-on id: {addon_id!r}")
    return addons_root() / clean


def activate_installed_addons() -> list[str]:
    """Prepend all existing isolated add-on directories to ``sys.path``."""
    activated: list[str] = []
    root = addons_root()
    for aid in sorted(ADDON_CATALOG.keys()):
        target = root / aid
        if target.is_dir():
            s = str(target)
            if s not in sys.path:
                sys.path.insert(0, s)
            activated.append(aid)
    importlib.invalidate_caches()
    return activated


def _module_available(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except Exception:
        return False


# Packages already bundled in the base Lytrize runtime. Skipping them when
# present avoids redundant ~40 MB downloads per add-on and C-extension ABI
# mismatches with the bundled runtime.
_SKIP_IF_PRESENT: dict[str, str] = {
    "pyarrow": "pyarrow",
}


def _effective_packages(packages: tuple[str, ...]) -> tuple[str, ...]:
    """Return only packages not already satisfied by the base runtime."""
    out: list[str] = []
    for pkg in packages:
        base_pkg = re.split(r"[<>=!~;\[\s]", pkg.strip(), maxsplit=1)[0].lower()
        mod = _SKIP_IF_PRESENT.get(base_pkg)
        if mod and _module_available(mod):
            continue
        out.append(pkg)
    return tuple(out) if out else packages


def addon_status(addon_id: str) -> dict[str, object]:
    """Inspect whether an add-on's modules are importable right now."""
    clean = str(addon_id or "").strip().lower()
    if clean not in ADDON_CATALOG:
        raise ValueError(f"Unknown add-on id: {addon_id!r}")
    activate_installed_addons()
    spec = ADDON_CATALOG[clean]
    missing = [m for m in spec.check_modules if not _module_available(m)]
    target = addon_dir(clean)
    return {
        "addon_id": spec.addon_id,
        "display_name": spec.display_name,
        "summary": spec.summary,
        "category": spec.category,
        "size_hint": spec.size_hint,
        "pip_packages": list(spec.pip_packages),
        "install_dir": str(target),
        "installed_locally": target.is_dir() and any(target.iterdir()),
        "ready": len(missing) == 0,
        "missing_modules": missing,
    }


def list_addons(category: Optional[str] = None) -> list[dict[str, object]]:
    """Return status dicts for all registered add-ons (optionally filtered)."""
    want = str(category or "").strip().lower()
    out: list[dict[str, object]] = []
    for aid in sorted(ADDON_CATALOG.keys()):
        spec = ADDON_CATALOG[aid]
        if want and spec.category != want:
            continue
        out.append(addon_status(aid))
    return out


def install_addon(
    addon_id: str,
    *,
    progress_cb: Optional[Callable[[str], None]] = None,
    timeout_sec: int = 300,
) -> dict[str, object]:
    """Install ``addon_id`` into its isolated folder using uv or pip."""
    clean = str(addon_id or "").strip().lower()
    if clean not in ADDON_CATALOG:
        raise ValueError(f"Unknown add-on id: {addon_id!r}")
    spec = ADDON_CATALOG[clean]
    target = addon_dir(clean)
    target.mkdir(parents=True, exist_ok=True)

    pkgs = _effective_packages(spec.pip_packages)
    cmd = _resolve_installer_cmd(target, pkgs)
    if cmd is None:
        if getattr(sys, "frozen", False):
            hint = (
                "Install uv (e.g. `winget install astral-sh.uv` on Windows) or Python with pip, "
                "restart Lytrize and click Install Add-On again, or run: "
                f"uv pip install --target {target} {' '.join(pkgs)}"
            )
        else:
            hint = (
                "No pip or uv installer found in this Python environment. "
                f"Install with: uv pip install --target {target} {' '.join(pkgs)}"
            )
        return {
            "ok": False,
            "addon_id": clean,
            "error": hint,
        }

    if progress_cb:
        progress_cb(f"Installing {spec.display_name}...")
    try:
        run_kwargs: dict[str, object] = {
            "capture_output": True,
            "text": True,
            "timeout": timeout_sec,
            "check": False,
        }
        if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            run_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = subprocess.run(cmd, **run_kwargs)
    except Exception as exc:
        return {"ok": False, "addon_id": clean, "error": str(exc)}

    if proc.returncode != 0:
        err_text = (proc.stderr or proc.stdout or "").strip()
        lines = [ln.strip() for ln in err_text.splitlines() if ln.strip()]
        msg = " | ".join(lines[-3:]) if lines else f"installer exited with code {proc.returncode}"
        return {"ok": False, "addon_id": clean, "error": msg}

    activate_installed_addons()
    status = addon_status(clean)
    if progress_cb:
        progress_cb(f"{spec.display_name} is ready.")
    return {"ok": bool(status["ready"]), **status}


def uninstall_addon(addon_id: str) -> bool:
    """Remove an add-on's isolated directory and remove it from ``sys.path``."""
    target = addon_dir(addon_id)
    s = str(target)
    while s in sys.path:
        sys.path.remove(s)
    if target.is_dir():
        shutil.rmtree(target, ignore_errors=True)
        importlib.invalidate_caches()
        return True
    return False


def _find_uv_executable() -> Optional[str]:
    """Locate uv, preferring a binary bundled alongside a frozen executable."""
    if getattr(sys, "frozen", False):
        exe_dir = pathlib.Path(sys.executable).resolve().parent
        candidates = [exe_dir / "uv.exe", exe_dir / "uv"]
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            mp = pathlib.Path(meipass)
            candidates.extend([mp / "uv.exe", mp / "uv"])
        for cand in candidates:
            if cand.is_file():
                return str(cand)
    return shutil.which("uv")


def _resolve_installer_cmd(
    target: pathlib.Path,
    packages: tuple[str, ...],
    *,
    extra_args: tuple[str, ...] = (),
) -> Optional[list[str]]:
    """Find a working package installer (uv, python -m pip, pip3 or pip) for venvs without pip."""
    uv_exe = _find_uv_executable()
    if uv_exe:
        uv_extra = list(extra_args)
        if "--extra-index-url" in uv_extra and "--index-strategy" not in uv_extra:
            uv_extra.extend(["--index-strategy", "unsafe-best-match"])
        py_args = ["--python", sys.executable] if not getattr(sys, "frozen", False) else []
        return [uv_exe, "pip", "install", *py_args, "--target", str(target), *uv_extra, *packages]

    python_exe = sys.executable
    if not getattr(sys, "frozen", False) and _module_available("pip"):
        return [
            python_exe, "-m", "pip", "install", "--prefer-binary",
            "--target", str(target), "--no-warn-script-location", *extra_args, *packages,
        ]

    for pip_name in ("pip3", "pip"):
        pip_exe = shutil.which(pip_name)
        if pip_exe:
            return [
                pip_exe, "install", "--prefer-binary",
                "--target", str(target), "--no-warn-script-location", *extra_args, *packages,
            ]

    if getattr(sys, "frozen", False):
        py_ext = shutil.which("python3") or shutil.which("python")
        if py_ext:
            return [
                py_ext, "-m", "pip", "install", "--prefer-binary",
                "--target", str(target), *extra_args, *packages,
            ]
    return None
