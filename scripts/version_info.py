#!/usr/bin/env python3
"""Versión de la aplicación y chequeo de actualizaciones (git).

La versión vive en el archivo VERSION de la raíz del repo (semver).
`hay_actualizacion()` solo hace `git fetch` (lectura); instalar una
actualización requiere una acción explícita (`actualizar()`), para no
pisar cambios locales sin avisar.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent


def version() -> str:
    try:
        return (BASE / "VERSION").read_text(encoding="utf-8").strip() or "?"
    except OSError:
        return "?"


def _git(*args: str, timeout: int = 60) -> str:
    r = subprocess.run(["git", "-C", str(BASE), *args],
                       capture_output=True, text=True, timeout=timeout)
    return (r.stdout or "").strip()


def commit() -> str:
    try:
        return _git("rev-parse", "--short", "HEAD") or "?"
    except Exception:
        return "?"


def remoto() -> str:
    try:
        return _git("remote", "get-url", "origin") or "—"
    except Exception:
        return "—"


def version_corta() -> str:
    return f"v{version()} ({commit()})"


def hay_actualizacion() -> tuple[bool, str]:
    """(disponible, detalle). Solo lectura: ejecuta `git fetch`."""
    if not shutil.which("git"):
        return False, "git no está instalado"
    try:
        _git("fetch", "origin", timeout=45)
        n = _git("rev-list", "--count", "HEAD..@{u}")
        if n and int(n) > 0:
            return True, f"Hay {n} commit(s) nuevo(s) en el remoto"
        return False, "Estás en la última versión"
    except Exception as e:
        return False, f"No se pudo comprobar la actualización: {e}"


def actualizar() -> tuple[bool, str]:
    """Instala la actualización con `git pull --ff-only` (sin mezclas)."""
    try:
        r = subprocess.run(["git", "-C", str(BASE), "pull", "--ff-only"],
                           capture_output=True, text=True, timeout=120)
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        return r.returncode == 0, (out[-800:] if out else "OK")
    except Exception as e:
        return False, str(e)
