#!/usr/bin/env python3
"""Envía oraciones automáticas por cumpleaños/onomásticos del día.

Se ejecuta en el workflow diario (antes o después de generar el saludo).
Para cada cumpleaños/onomástico de hoy:
  - Genera la oración con la Edge Function `generar-oracion`
  - La envía al canal de Telegram (o al chat del suscriptor si se prefiere)
"""
from __future__ import annotations

import os
import sys
from datetime import date

import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
GENERAR_ORACION_FUNC = os.environ.get("GENERAR_ORACION_FUNC",
    "https://ncknkvctkeidemrfrnkp.functions.supabase.co/generar-oracion")


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def headers() -> dict:
    return {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}


def hoy_md() -> tuple[int, int]:
    h = date.today()
    return h.month, h.day


def cumpleanos_de_hoy() -> list[dict]:
    mes, dia = hoy_md()
    # Buscar todos los cumpleaños activos cuyo día/mes coincida
    # Usamos PostgREST con filtro de mes y día (extraemos con SQL)
    # Como PostgREST no tiene extract(), hacemos dos consultas:
    # 1. Obtenemos todos los activos
    # 2. Filtramos en Python (la tabla es pequeña)
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/cumpleanos?activo=eq.true&select=*,suscriptor:chat_id",
            headers=headers(), timeout=30)
        r.raise_for_status()
        todos = r.json()
    except Exception as e:
        log(f"[cumpleanos] error consultando: {e}")
        return []

    hoy = date.today()
    resultado = []
    for c in todos:
        try:
            f = date.fromisoformat(c["fecha"])
            if f.month == mes and f.day == dia:
                # Obtener chat_id del suscriptor
                sus = requests.get(
                    f"{SUPABASE_URL}/rest/v1/suscriptores?id=eq.{c['suscriptor_id']}&select=chat_id",
                    headers=headers(), timeout=15).json()
                if sus:
                    c["chat_id"] = sus[0]["chat_id"]
                resultado.append(c)
        except Exception:
            continue
    return resultado


def generar_oracion(categoria: str, motivo: str, nombre: str, tono: str = "cercano") -> dict | None:
    payload = {
        "fecha": date.today().isoformat(),
        "categoria": categoria,
        "motivo": motivo,
        "tono": tono,
    }
    h = headers()
    h["Content-Type"] = "application/json"
    try:
        r = requests.post(GENERAR_ORACION_FUNC, headers=h, json=payload, timeout=60)
        if r.ok:
            return r.json()
    except Exception as e:
        log(f"[cumpleanos] error generando oración: {e}")
    return None


def enviar_telegram(chat_id: str, texto: str) -> bool:
    if not TELEGRAM_TOKEN:
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": chat_id, "text": texto, "parse_mode": "HTML"}, timeout=30)
        return r.ok
    except Exception as e:
        log(f"[cumpleanos] error enviando a {chat_id}: {e}")
        return False


def main() -> int:
    if not all([SUPABASE_URL, SUPABASE_KEY]):
        log("[cumpleanos] faltan variables Supabase")
        return 0

    items = cumpleanos_de_hoy()
    if not items:
        log("[cumpleanos] sin cumpleaños/onomásticos hoy")
        return 0

    log(f"[cumpleanos] {len(items)} fecha(s) especial(es) hoy")

    for c in items:
        motivo = f"{c['tipo']} de {c['nombre']}" + (f" — {c['descripcion']}" if c.get("descripcion") else "")
        oracion = generar_oracion(c["tipo"], motivo, c["nombre"], "cercano")
        if not oracion:
            log(f"[cumpleanos] no se generó oración para {c['nombre']}")
            continue

        # Texto para Telegram
        texto = (
            f"🎂 <b>{oracion['titulo']}</b>\n\n"
            f"{oracion['cuerpo']}\n\n"
            f"📖 {oracion['referencia']}\n\n"
            f"— Hecho con fe por ♥ JJ Genial Labs"
        )

        # Enviar al canal principal (o al chat del suscriptor si se quiere personalizado)
        chat_destino = TELEGRAM_CHAT_ID or c.get("chat_id")
        if chat_destino:
            if enviar_telegram(chat_destino, texto):
                log(f"[cumpleanos] enviado para {c['nombre']} a {chat_destino}")
            else:
                log(f"[cumpleanos] falló envío para {c['nombre']}")
        else:
            log(f"[cumpleanos] sin destino para {c['nombre']}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
