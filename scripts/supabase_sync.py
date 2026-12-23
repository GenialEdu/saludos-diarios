#!/usr/bin/env python3
"""Sincroniza los 3 mensajes del día con Supabase (Postgres + Storage).

Requiere SUPABASE_URL y SUPABASE_KEY (secret key / service_role) como
variables de entorno. Si no están configuradas, avisa y termina sin error
para no romper el flujo principal.

Comportamiento:
- Sube a Storage las imágenes (jpg + svg) del día vigente.
- Hace upsert de los mensajes (lectura, salmo, evangelio y santo del día) en public.mensajes.
- Respeta las ediciones hechas en la página revisar.html: si el estado es
  "editado" o "aprobado" no pisa el texto, salvo que REGENERAR=true.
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
REGENERAR = str(os.environ.get("REGENERAR", "")).lower() in ("true", "1", "yes", "si", "sí")
ESTADOS_QUE_PROTEGE = {"editado", "aprobado"}


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _headers(content_type: str = "application/json") -> dict:
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": content_type,
    }


def leer_existentes() -> dict:
    """Devuelve {(fecha, tipo): estado} de la tabla mensajes."""
    url = f"{SUPABASE_URL}/rest/v1/mensajes?select=fecha,tipo,estado"
    try:
        r = requests.get(url, headers=_headers(), timeout=30)
        if r.status_code >= 300:
            log(f"[supabase] no se pudo leer mensajes: {r.status_code} {r.text[:200]}")
            return {}
        return {(x["fecha"], x["tipo"]): x.get("estado") for x in r.json()}
    except Exception as e:
        log(f"[supabase] lectura falló: {e}")
        return {}


def upsert_mensaje(row: dict) -> None:
    url = f"{SUPABASE_URL}/rest/v1/mensajes"
    headers = _headers()
    headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
    r = requests.post(url, json=row, headers=headers, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"upsert {row.get('fecha')}/{row.get('tipo')} -> {r.status_code}: {r.text[:300]}")


def subir_archivo(ruta_relativa: str, contenido: bytes, content_type: str) -> str:
    url = f"{SUPABASE_URL}/storage/v1/object/{BUCKET}/{ruta_relativa}"
    headers = _headers(content_type)
    headers["x-upsert"] = "true"  # sobrescribe si ya existe (evita 409)
    r = requests.post(url, data=contenido, headers=headers, timeout=90)
    if r.status_code >= 300:
        raise RuntimeError(f"upload {ruta_relativa} -> {r.status_code}: {r.text[:300]}")
    return f"{SUPABASE_URL}/storage/v1/object/public/{BUCKET}/{ruta_relativa}"


def main() -> int:
    if not SUPABASE_URL or not SUPABASE_KEY:
        log("[supabase] SUPABASE_URL/SUPABASE_KEY no configuradas; se omite la sincronización.")
        return 0

    ultimo = DOCS / "ultimo.json"
    if not ultimo.exists():
        log("[supabase] no hay ultimo.json; nada que sincronizar.")
        return 0

    u = json.loads(ultimo.read_text(encoding="utf-8"))
    fecha = u.get("fecha")
    mensajes = u.get("mensajes") or []
    if not fecha or not mensajes:
        log("[supabase] ultimo.json sin mensajes; nada que sincronizar.")
        return 0

    existentes = leer_existentes()

    # Imágenes del día vigente -> Storage.
    urls: dict[str, str | None] = {}
    for msg in mensajes:
        tipo = msg.get("tipo", "")
        urls[tipo] = None
        for nombre, ctype in ((f"{tipo}.jpg", "image/jpeg"), (f"{tipo}.svg", "image/svg+xml"),
                              (f"{tipo}_ia.jpg", "image/jpeg")):
            archivo = HIST / fecha / nombre
            if not archivo.exists():
                continue
            try:
                publica = subir_archivo(f"{fecha}/{nombre}", archivo.read_bytes(), ctype)
                if nombre == f"{tipo}.jpg":   # la variante IA no pisa la URL
                    urls[tipo] = publica
            except Exception as e:
                log(f"[supabase] storage {fecha}/{nombre}: {e}")

    errores = 0
    procesados = 0
    conservados = 0
    for msg in mensajes:
        tipo = msg.get("tipo", "")
        estado_previo = existentes.get((fecha, tipo))
        try:
            row: dict = {"fecha": fecha, "tipo": tipo}
            if urls.get(tipo):
                row["imagen_url"] = urls[tipo]

            if estado_previo in ESTADOS_QUE_PROTEGE and not REGENERAR:
                # El usuario ya eligió/editó este mensaje: no se toca el texto.
                if len(row) > 2:
                    upsert_mensaje(row)
                conservados += 1
                log(f"[supabase] {tipo}: estado '{estado_previo}', se conserva el texto.")
                continue

            row.update({
                "encabezado": msg.get("encabezado", ""),
                "cuerpo": msg.get("cuerpo", ""),
                "cierre": msg.get("cierre", ""),
                "referencia": msg.get("referencia", ""),
                "frase": msg.get("frase", ""),
                "fuente": msg.get("fuente", ""),
                "motivo": msg.get("motivo", ""),
                "estado": "borrador" if REGENERAR else (estado_previo or "borrador"),
            })
            if REGENERAR:
                row["editado_en"] = None  # al regenerar se limpia la marca de edición
            upsert_mensaje(row)
            procesados += 1
        except Exception as e:
            errores += 1
            log(f"[supabase] fila {fecha}/{tipo}: {e}")

    log(
        f"[supabase] {fecha}: {procesados} mensajes sincronizados, "
        f"{conservados} conservados (editados/aprobados), {errores} con error."
    )
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
