#!/usr/bin/env python3
"""Envía a Telegram los mensajes aprobados que aún no se han enviado.

Requiere como variables de entorno:
    SUPABASE_URL, SUPABASE_KEY   (secret key / service_role)
    TELEGRAM_BOT_TOKEN           (token de @BotFather)
    TELEGRAM_CHAT_ID             (id del canal privado, p. ej. -1001234567890)

Flujo:
  1. Consulta public.mensajes donde estado='aprobado' y enviado_en is null.
  2. Reclama la fila (UPDATE ... enviado_en=now() con condición de no enviada).
  3. Envía foto + texto al canal.
  4. Si el envío falla, devuelve enviado_en a null para reintentar.

Si no hay nada pendiente termina rápido y sin error.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timezone

import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

PIE_BASE = "— Hecho con fe por ♥ JJ Genial Labs"
MAX_CAPTION = 1024  # límite de Telegram para el pie de la foto


def pie(fecha: str) -> str:
    """Pie con el contador del proyecto («Día N», ver scripts/contador.py)."""
    try:
        import contador
        return f"{PIE_BASE} · Día {contador.dia_n(date.fromisoformat(fecha))}"
    except Exception:
        return PIE_BASE


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _headers(content_type: str = "application/json") -> dict:
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": content_type,
    }


def pendientes() -> list[dict]:
    filtros = "estado=eq.aprobado&enviado_en=is.null"
    solo_fecha = os.environ.get("SOLO_FECHA", "").strip()
    solo_tipo = os.environ.get("SOLO_TIPO", "").strip()
    if solo_fecha:
        filtros += f"&fecha=eq.{solo_fecha}"
    if solo_tipo:
        filtros += f"&tipo=eq.{solo_tipo}"
    url = (
        f"{SUPABASE_URL}/rest/v1/mensajes"
        f"?{filtros}"
        "&select=fecha,tipo,encabezado,cuerpo,cierre,referencia,imagen_url"
        "&order=fecha.asc"
    )
    r = requests.get(url, headers=_headers(), timeout=30)
    r.raise_for_status()
    return r.json()


def reclamar(fecha: str, tipo: str) -> bool:
    """Marca enviado_en=now() solo si aún es null. Devuelve True si lo logra."""
    url = f"{SUPABASE_URL}/rest/v1/mensajes?fecha=eq.{fecha}&tipo=eq.{tipo}&enviado_en=is.null"
    headers = _headers()
    headers["Prefer"] = "return=representation"
    body = {"enviado_en": datetime.now(timezone.utc).isoformat()}
    r = requests.patch(url, json=body, headers=headers, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"reclamar {fecha}/{tipo} -> {r.status_code}: {r.text[:200]}")
    return bool(r.json())


def liberar(fecha: str, tipo: str) -> None:
    """Devuelve enviado_en a null para que se reintente en la próxima corrida."""
    url = f"{SUPABASE_URL}/rest/v1/mensajes?fecha=eq.{fecha}&tipo=eq.{tipo}"
    headers = _headers()
    headers["Prefer"] = "return=minimal"
    try:
        requests.patch(url, json={"enviado_en": None}, headers=headers, timeout=30)
    except Exception as e:
        log(f"[telegram] no se pudo liberar {fecha}/{tipo}: {e}")


def texto_mensaje(row: dict) -> str:
    partes = [
        (row.get("encabezado") or "").strip(),
        "",
        (row.get("cuerpo") or "").strip(),
        "",
        ("📖 " + row["referencia"]) if row.get("referencia") else "",
        "",
        (row.get("cierre") or "").strip(),
        "",
        pie(row.get("fecha") or ""),
    ]
    texto = "\n".join(partes)
    # colapsa líneas dobles sobrantes
    while "\n\n\n" in texto:
        texto = texto.replace("\n\n\n", "\n\n")
    return texto.strip()[:MAX_CAPTION]


def enviar_telegram(row: dict) -> None:
    caption = texto_mensaje(row)
    api = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
    payload = {"chat_id": TELEGRAM_CHAT_ID, "caption": caption}

    imagen = row.get("imagen_url")
    ultimo_error = ""

    # 1) Intento con la URL pública de la imagen.
    if imagen:
        payload["photo"] = imagen
        try:
            r = requests.post(f"{api}/sendPhoto", json=payload, timeout=60)
            if r.status_code == 200:
                return
            ultimo_error = f"sendPhoto(url) -> {r.status_code}: {r.text[:200]}"
        except Exception as e:
            ultimo_error = f"sendPhoto(url) -> {e}"

    # 2) Respaldo: subo los bytes de la imagen.
    if imagen:
        try:
            img = requests.get(imagen, timeout=60)
            img.raise_for_status()
            data = {"chat_id": TELEGRAM_CHAT_ID, "caption": caption}
            r = requests.post(
                f"{api}/sendPhoto",
                data=data,
                files={"photo": ("saludo.jpg", img.content, "image/jpeg")},
                timeout=90,
            )
            if r.status_code == 200:
                return
            ultimo_error = f"sendPhoto(bytes) -> {r.status_code}: {r.text[:200]}"
        except Exception as e:
            ultimo_error = f"sendPhoto(bytes) -> {e}"

    # 3) Último recurso: solo texto.
    try:
        r = requests.post(
            f"{api}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": caption},
            timeout=60,
        )
        if r.status_code == 200:
            log(f"[telegram] {row['fecha']}/{row['tipo']}: enviado sin imagen.")
            return
        ultimo_error = f"sendMessage -> {r.status_code}: {r.text[:200]}"
    except Exception as e:
        ultimo_error = f"sendMessage -> {e}"

    raise RuntimeError(ultimo_error)


def main() -> int:
    faltan = [v for k, v in {
        "SUPABASE_URL": SUPABASE_URL, "SUPABASE_KEY": SUPABASE_KEY,
        "TELEGRAM_BOT_TOKEN": TELEGRAM_TOKEN, "TELEGRAM_CHAT_ID": TELEGRAM_CHAT_ID,
    }.items() if not v]
    if faltan:
        log(f"[telegram] faltan variables: {', '.join(faltan)}; se omite el envío.")
        return 0

    try:
        rows = pendientes()
    except Exception as e:
        log(f"[telegram] no se pudo consultar pendientes: {e}")
        return 1

    if not rows:
        log("[telegram] nada pendiente de enviar.")
        return 0

    errores = 0
    enviados = 0
    for row in rows:
        clave = f"{row['fecha']}/{row['tipo']}"
        try:
            if not reclamar(row["fecha"], row["tipo"]):
                log(f"[telegram] {clave}: ya estaba enviado; se omite.")
                continue
            enviar_telegram(row)
            enviados += 1
            log(f"[telegram] {clave}: enviado al canal ✅")
        except Exception as e:
            errores += 1
            liberar(row["fecha"], row["tipo"])
            log(f"[telegram] {clave}: falló -> {e}")

    log(f"[telegram] {enviados} enviados, {errores} con error.")
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
