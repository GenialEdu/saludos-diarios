#!/usr/bin/env python3
"""Sincroniza el historial con Supabase (Postgres + Storage).

Requiere SUPABASE_URL y SUPABASE_KEY (service_role) como variables de entorno.
Si no están configuradas, hace una advertencia y termina sin error para que el
flujo principal no se rompa.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests

BASE = Path(__file__).resolve().parent.parent
DOCS = BASE / "docs"
HIST = DOCS / "historial"

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
BUCKET = "saludos"


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _headers(content_type: str = "application/json") -> dict:
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": content_type,
    }


def upsert_saludo(row: dict) -> None:
    url = f"{SUPABASE_URL}/rest/v1/saludos"
    headers = _headers()
    headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
    r = requests.post(url, json=row, headers=headers, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"upsert {row['fecha']} -> {r.status_code}: {r.text[:300]}")


def subir_archivo(ruta_relativa: str, contenido: bytes, content_type: str) -> str:
    url = f"{SUPABASE_URL}/storage/v1/object/{BUCKET}/{ruta_relativa}"
    r = requests.post(url, data=contenido, headers=_headers(content_type), timeout=90)
    if r.status_code >= 300:
        raise RuntimeError(f"upload {ruta_relativa} -> {r.status_code}: {r.text[:300]}")
    return f"{SUPABASE_URL}/storage/v1/object/public/{BUCKET}/{ruta_relativa}"


def main() -> int:
    if not SUPABASE_URL or not SUPABASE_KEY:
        log("[supabase] SUPABASE_URL/SUPABASE_KEY no configuradas; se omite la sincronización.")
        return 0

    metas = sorted(HIST.glob("*/meta.json"))
    if not metas:
        log("[supabase] no hay meta.json que sincronizar.")
        return 0

    # Sube los archivos del saludo vigente a Storage y obtiene sus URLs públicas.
    ultimo = DOCS / "ultimo.json"
    png_url = svg_url = None
    fecha_ultimo = None
    if ultimo.exists():
        u = json.loads(ultimo.read_text(encoding="utf-8"))
        fecha_ultimo = u.get("fecha")
        carpeta = HIST / fecha_ultimo
        jpg = carpeta / "saludo.jpg"
        svg = carpeta / "ilustracion.svg"
        try:
            if jpg.exists():
                png_url = subir_archivo(f"{fecha_ultimo}/saludo.jpg", jpg.read_bytes(), "image/jpeg")
            if svg.exists():
                svg_url = subir_archivo(
                    f"{fecha_ultimo}/ilustracion.svg", svg.read_bytes(), "image/svg+xml"
                )
        except Exception as e:
            log(f"[supabase] storage: {e}")

    errores = 0
    for mp in metas:
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
            row = {
                "fecha": m["fecha"],
                "saludo": m.get("saludo", ""),
                "frase": m.get("frase", ""),
                "referencia": m.get("referencia", ""),
                "evangelio": m.get("evangelio", ""),
                "temporada": m.get("temporada", ""),
                "color": m.get("color", ""),
                "celebracion": m.get("celebracion", ""),
                "svg": m.get("svg", ""),
                "creado_en": m.get("creado_en"),
            }
            if m["fecha"] == fecha_ultimo:
                row["png_url"] = png_url
                row["svg_url"] = svg_url
            upsert_saludo(row)
        except Exception as e:
            errores += 1
            log(f"[supabase] fila {mp.parent.name}: {e}")

    log(f"[supabase] {len(metas)} filas procesadas, {errores} con error.")
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
