#!/usr/bin/env python3
"""Contador de días del saludo diario (proyecto desde 2026-12-06).

- dia_n(fecha): "Día N" del proyecto (calendario, incluye el día 1 = primer
  saludo). Se muestra en el pie de la imagen y del mensaje compartido.
- dias_publicados(): días con al menos un mensaje realmente enviado al canal
  (mensajes.enviado_en). Respaldo sin Supabase: carpetas del historial.
- hitos: 180 y 365 días (≈ 6 y 12 meses) → recordatorio.py avisa para
  publicar el logro en las redes.

Uso:
    python scripts/contador.py            # imprime el resumen en JSON
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

import requests

BASE = Path(__file__).resolve().parent.parent
HIST = BASE / "docs" / "historial"

# Primer saludo del proyecto (respaldo si Supabase no está disponible).
INICIO_DEFECTO = date(2026, 12, 6)
HITOS = (180, 365)


def _supabase():
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_KEY", "")
    if not (url and key):
        return None, None
    return url, {"apikey": key, "Authorization": f"Bearer {key}"}


def inicio() -> date:
    """Fecha del primer saludo: min(fecha) en Supabase o el respaldo."""
    url, hdr = _supabase()
    if url:
        try:
            r = requests.get(
                f"{url}/rest/v1/mensajes?select=fecha&order=fecha.asc&limit=1",
                headers=hdr, timeout=30)
            r.raise_for_status()
            filas = r.json()
            if filas and filas[0].get("fecha"):
                return date.fromisoformat(filas[0]["fecha"])
        except Exception as e:
            print(f"[contador] sin inicio en Supabase ({e}); "
                  f"uso {INICIO_DEFECTO}", file=sys.stderr)
    return INICIO_DEFECTO


def dia_n(fecha: date | None = None) -> int:
    """Número de día del proyecto (1 = primer saludo, incluye hoy)."""
    fecha = fecha or datetime.now().astimezone().date()
    return max(1, (fecha - inicio()).days + 1)


def dias_publicados() -> int:
    """Días con al menos un mensaje enviado al canal (enviado_en not null)."""
    url, hdr = _supabase()
    if url:
        try:
            r = requests.get(
                f"{url}/rest/v1/mensajes?enviado_en=not.is.null&select=fecha",
                headers={**hdr, "Prefer": "count=exact"}, timeout=30)
            cr = r.headers.get("content-range", "")
            total = cr.split("/")[-1] if "/" in cr else "0"
            filas = r.json() if r.ok else []
            return len({f["fecha"] for f in filas}) or int(total)
        except Exception as e:
            print(f"[contador] sin publicados en Supabase ({e}); "
                  "uso el historial", file=sys.stderr)
    if HIST.exists():
        return sum(1 for d in HIST.iterdir()
                   if d.is_dir() and d.name[:4].isdigit())
    return 0


def es_hito(dia: int) -> bool:
    """¿Hoy se cumple un hito de 6 o 12 meses?"""
    return any(dia % h == 0 for h in HITOS)


def resumen() -> dict:
    hoy = datetime.now().astimezone().date()
    return {
        "inicio": inicio().isoformat(),
        "fecha": hoy.isoformat(),
        "dia_n": dia_n(hoy),
        "publicados": dias_publicados(),
        "hito": dia_n(hoy) if es_hito(dia_n(hoy)) else None,
    }


if __name__ == "__main__":
    print(json.dumps(resumen(), ensure_ascii=False, indent=2))
