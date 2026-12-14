#!/usr/bin/env python3
"""Recordatorio 07:00 MX + recordatorios de onomásticos (1 y 7 días antes).

- 07:00 MX: si no hay mensajes aprobados, avisa con enlace a revisar.html
- 07:00 MX: también avisa de onomásticos en 1 y 7 días (para que prepares oración)
- Solo se envía entre 06:00 y 11:00 MX; fuera de ventana se omite (el cron
  interno de GitHub a veces ejecuta de noche y una vez al día basta: guardia
  `recordatorio_ultimo` en preferencias).
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

TZ_MX = ZoneInfo("America/Mexico_City")  # hora del centro de México
CLAVE_ULTIMO = "recordatorio_ultimo"     # guardia anti-reenvío del día
VENTANA = (6, 11)  # solo avisar en la mañana MX; una corrida nocturna se omite


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def headers() -> dict:
    return {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}


def hoy_mx() -> date:
    return datetime.now(TZ_MX).date()


def _ya_enviado(hoy: date) -> bool:
    """¿Ya se mandó el recordatorio de esta fecha MX? (guardia anti-duplicados)."""
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/preferencias"
            f"?clave=eq.{CLAVE_ULTIMO}&select=valor",
            headers=headers(), timeout=30)
        r.raise_for_status()
        filas = r.json()
        if filas:
            valor = json.loads(filas[0].get("valor") or "{}")
            return valor.get("fecha") == hoy.isoformat()
    except Exception as e:
        log(f"[recordatorio] error verificando guardia: {e}")
    return False


def _marcar_enviado(hoy: date) -> None:
    try:
        requests.post(
            f"{SUPABASE_URL}/rest/v1/preferencias",
            # resolution=merge-duplicates hace efectivo on_conflict (upsert)
            headers={**headers(),
                     "Prefer": "return=minimal, resolution=merge-duplicates"},
            params={"on_conflict": "clave"},
            json={"clave": CLAVE_ULTIMO,
                  "valor": json.dumps({"fecha": hoy.isoformat()})},
            timeout=30)
    except Exception as e:
        log(f"[recordatorio] error marcando guardia: {e}")


def obtener_onomasticos() -> list[dict]:
    """Onomásticos activos con suscriptor."""
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/cumpleanos?activo=eq.true&tipo=eq.onomastico&select=*,suscriptores(chat_id)",
            headers=headers(), timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        log(f"[recordatorio] error onomásticos: {e}")
        return []


def dias_hasta(fecha_iso: str, desde: date) -> int | None:
    try:
        f = date.fromisoformat(fecha_iso)
        prox = date(desde.year, f.month, f.day)
        if prox < desde:
            prox = date(desde.year + 1, f.month, f.day)
        return (prox - desde).days
    except Exception:
        return None


def main() -> int:
    faltan = [k for k, v in {
        "SUPABASE_URL": SUPABASE_URL, "SUPABASE_KEY": SUPABASE_KEY,
        "TELEGRAM_BOT_TOKEN": TELEGRAM_TOKEN, "TELEGRAM_CHAT_ID": TELEGRAM_CHAT_ID,
    }.items() if not v]
    if faltan:
        log(f"[recordatorio] faltan {', '.join(faltan)}")
        return 0

    hoy = hoy_mx()
    ahora_mx = datetime.now(TZ_MX)
    if not (VENTANA[0] <= ahora_mx.hour < VENTANA[1]):
        log(f"[recordatorio] fuera de ventana ({ahora_mx:%H:%M} MX); no se envía")
        return 0
    if _ya_enviado(hoy):
        log("[recordatorio] ya enviado hoy; se omite")
        return 0
    hoy_str = hoy.strftime("%d/%m/%Y")

    # 1. Recordatorio saludo diario
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/mensajes?fecha=eq.{hoy.isoformat()}&estado=eq.aprobado&enviado_en=is.null&select=tipo",
            headers=headers(), timeout=30)
        r.raise_for_status()
        pendientes = r.json()
    except Exception as e:
        log(f"[recordatorio] error consultando mensajes: {e}")
        return 1

    lineas = [f"☀️ <b>Recordatorio {hoy_str}</b>"]

    if not pendientes:
        lineas.append("❌ Aún no hay ningún mensaje aprobado para enviar hoy.")
        lineas.append("👉 <a href='https://genialedu.github.io/saludos-diarios/revisar.html'>Abre revisar.html</a>, elige y aprueba el saludo.")
    else:
        lineas.append(f"✅ Hay {len(pendientes)} mensaje(s) aprobado(s) listos para enviar.")

    # 2. Recordatorios onomásticos Y CUMPLEAÑOS (1 y 7 días)
    onom = obtener_onomasticos()
    avisos = []
    for o in onom:
        d = dias_hasta(o["fecha"], hoy)
        if d in (1, 7):
            cuando = "mañana" if d == 1 else "en 7 días"
            avisos.append(f"  • <b>{o['nombre']}</b> — {cuando} ({o['fecha'][5:]})" + (f" · {o['descripcion']}" if o.get("descripcion") else ""))

    # También cumpleaños
    cumple = obtener_cumpleanos()
    for c in cumple:
        d = dias_hasta(c["fecha"], hoy)
        if d in (1, 7):
            cuando = "mañana" if d == 1 else "en 7 días"
            avisos.append(f"  • 🎂 <b>{c['nombre']}</b> — {cuando} ({c['fecha'][5:]})" + (f" · {c['descripcion']}" if c.get("descripcion") else ""))

    if avisos:
        lineas.append("\n⏰ <b>Fechas especiales próximas:</b>")
        lineas.extend(avisos)
        lineas.append("\n💡 Prepara la oración con /cumpleaños en el bot o desde revisar.html.")

    lineas.append("\n— Hecho con fe por ♥ JJ Genial Labs")
    texto = "\n".join(lineas)

    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": texto, "parse_mode": "HTML"}, timeout=30)
        r.raise_for_status()
        log("[recordatorio] aviso enviado ✅")
        _marcar_enviado(hoy)
    except Exception as e:
        log(f"[recordatorio] falló envío: {e}")
        return 1
    return 0


def obtener_cumpleanos() -> list[dict]:
    """Cumpleaños activos (tipo cumpleanos)."""
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/cumpleanos?activo=eq.true&tipo=eq.cumpleanos&select=*,suscriptores(chat_id)",
            headers=headers(), timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        log(f"[recordatorio] error cumpleaños: {e}")
        return []


def dias_hasta(fecha_iso: str, desde: date) -> int | None:
    try:
        f = date.fromisoformat(fecha_iso)
        prox = date(desde.year, f.month, f.day)
        if prox < desde:
            prox = date(desde.year + 1, f.month, f.day)
        return (prox - desde).days
    except Exception:
        return None


if __name__ == "__main__":
    sys.exit(main())
