#!/usr/bin/env python3
"""Envía oraciones y recordatorios por cumpleaños/onomásticos.

Funcionalidades:
1. DÍA DEL EVENTO: genera oración y la envía al canal para revisión
2. RECORDATORIOS: 7 días y 1 día antes de onomásticos (no cumpleaños)
   - Envía mensaje de aviso al canal: "En 7 días es el onomástico de X"
3. IMPORTACIÓN GOOGLE CALENDAR: exporta tu calendario a .ics y súbelo a
   Supabase Storage bucket `calendario` como `google.ics`; el script lo parsea
   y crea/actualiza registros en `cumpleanos`.

Ejecución: workflow `cumpleanos.yml` a las 06:35 MX (después del saludo diario).
"""
from __future__ import annotations

import os
import re
import sys
import icalendar
from datetime import date, datetime, timedelta

import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
GENERAR_ORACION_FUNC = os.environ.get("GENERAR_ORACION_FUNC",
    "https://ncknkvctkeidemrfrnkp.functions.supabase.co/generar-oracion")
# Bucket de Storage donde subes el .ics exportado de Google Calendar
ICAL_BUCKET = "calendario"
ICAL_OBJECT = "google.ics"


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def headers() -> dict:
    return {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}


def hoy() -> date:
    return date.today()


def fecha_mas_dias(d: date, dias: int) -> date:
    return d + timedelta(days=dias)


def obtener_todos_cumpleanos() -> list[dict]:
    """Devuelve todos los cumpleaños/onomásticos activos con chat_id del suscriptor."""
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/cumpleanos?activo=eq.true&select=*",
            headers=headers(), timeout=30)
        r.raise_for_status()
        items = r.json()
    except Exception as e:
        log(f"[cumpleanos] error consultando: {e}")
        return []

    # Enriquecer con chat_id del suscriptor
    for c in items:
        try:
            sus = requests.get(
                f"{SUPABASE_URL}/rest/v1/suscriptores?id=eq.{c['suscriptor_id']}&select=chat_id",
                headers=headers(), timeout=15).json()
            if sus:
                c["chat_id"] = sus[0]["chat_id"]
        except Exception:
            pass
    return items


def coincide_hoy(fecha_iso: str, objetivo: date) -> bool:
    """True si el día/mes de fecha_iso coincide con objetivo (ignora año)."""
    try:
        f = date.fromisoformat(fecha_iso)
        return f.month == objetivo.month and f.day == objetivo.day
    except Exception:
        return False


def dias_hasta(fecha_iso: str, desde: date) -> int | None:
    """Días desde 'desde' hasta la próxima ocurrencia de fecha_iso (solo día/mes)."""
    try:
        f = date.fromisoformat(fecha_iso)
        # Próxima ocurrencia este año
        prox = date(desde.year, f.month, f.day)
        if prox < desde:
            prox = date(desde.year + 1, f.month, f.day)
        return (prox - desde).days
    except Exception:
        return None


def generar_oracion(categoria: str, motivo: str, nombre: str, tono: str = "cercano") -> dict | None:
    payload = {"fecha": hoy().isoformat(), "categoria": categoria, "motivo": motivo, "tono": tono}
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


def formatear_evento(c: dict, prefijo: str = "") -> str:
    o = generar_oracion(c["tipo"], f"{c['tipo']} de {c['nombre']}" + (f" — {c['descripcion']}" if c.get("descripcion") else ""), c["nombre"], "cercano")
    if not o:
        return ""
    return (
        f"{prefijo}🎂 <b>{o['titulo']}</b>\n\n"
        f"{o['cuerpo']}\n\n"
        f"📖 {o['referencia']}\n\n"
        f"— Hecho con fe por ♥ JJ Genial Labs"
    )


def formatear_recordatorio(c: dict, dias: int) -> str:
    cuando = "mañana" if dias == 1 else f"en {dias} días"
    return (
        f"⏰ <b>Recordatorio: {c['tipo'].capitalize()} {cuando}</b>\n\n"
        f"👤 <b>{c['nombre']}</b>\n"
        f"📅 {c['fecha'][5:]} ({c['tipo']})" + (f"\n📝 {c['descripcion']}" if c.get("descripcion") else "") + "\n\n"
        f"— Hecho con fe por ♥ JJ Genial Labs"
    )


# ---------- IMPORTACIÓN GOOGLE CALENDAR ----------
def importar_desde_google_calendar() -> int:
    """Descarga el .ics de Storage, parsea eventos recurrentes y upserta en cumpleanos."""
    if not all([SUPABASE_URL, SUPABASE_KEY]):
        return 0

    # 1. Descargar .ics del bucket
    url_ics = f"{SUPABASE_URL}/storage/v1/object/public/{ICAL_BUCKET}/{ICAL_OBJECT}"
    try:
        r = requests.get(url_ics, timeout=30)
        if r.status_code == 404:
            log("[importar] no hay archivo google.ics en bucket 'calendario'")
            return 0
        r.raise_for_status()
        ics_content = r.content
    except Exception as e:
        log(f"[importar] error descargando .ics: {e}")
        return 0

    # 2. Parsear con icalendar
    cal = icalendar.Calendar.from_ical(ics_content)
    hoy_ = hoy()
    creados = 0
    actualizados = 0

    for component in cal.walk():
        if component.name != "VEVENT":
            continue

        summary = str(component.get("SUMMARY", "")).strip()
        if not summary:
            continue

        # Detectar tipo por palabras clave en el título
        tipo = "otro"
        lower = summary.lower()
        if "onomástic" in lower or "onomastico" in lower or "santo" in lower:
            tipo = "onomastico"
        elif "cumpleaños" in lower or "cumple" in lower or "🎂" in lower:
            tipo = "cumpleanos"
        elif "aniversario" in lower or "boda" in lower:
            tipo = "aniversario"

        dtstart = component.get("DTSTART")
        if not dtstart:
            continue
        dt = dtstart.dt
        if isinstance(dt, datetime):
            fecha = dt.date()
        elif isinstance(dt, date):
            fecha = dt
        else:
            continue

        # Buscar suscriptor (asumimos uno solo por ahora, el dueño del canal)
        # En producción podrías mapear por descripción o calendario origen
        sus = requests.get(
            f"{SUPABASE_URL}/rest/v1/suscriptores?activo=eq.true&select=id&limit=1",
            headers=headers(), timeout=15).json()
        if not sus:
            log("[importar] no hay suscriptores activos")
            continue
        suscriptor_id = sus[0]["id"]

        # Upsert en cumpleanos (clave única: suscriptor_id + nombre + tipo + fecha día/mes)
        # Como PostgREST no tiene ON CONFLICT por expresión, usamos filtro manual
        existing = requests.get(
            f"{SUPABASE_URL}/rest/v1/cumpleanos?suscriptor_id=eq.{suscriptor_id}&nombre=eq.{summary}&tipo=eq.{tipo}&select=id",
            headers=headers(), timeout=15).json()

        payload = {
            "suscriptor_id": suscriptor_id,
            "nombre": summary,
            "fecha": fecha.isoformat(),  # guardamos con año real, pero comparamos solo día/mes
            "tipo": tipo,
            "descripcion": str(component.get("DESCRIPTION", "")).strip(),
            "activo": True,
        }

        if existing:
            requests.patch(
                f"{SUPABASE_URL}/rest/v1/cumpleanos?id=eq.{existing[0]['id']}",
                headers={**headers(), "Prefer": "return=minimal"},
                json=payload, timeout=15).raise_for_status()
            actualizados += 1
        else:
            requests.post(
                f"{SUPABASE_URL}/rest/v1/cumpleanos",
                headers={**headers(), "Prefer": "return=minimal"},
                json=payload, timeout=15).raise_for_status()
            creados += 1

    log(f"[importar] creados: {creados}, actualizados: {actualizados}")
    return creados + actualizados


# ---------- MAIN ----------
def main() -> int:
    if not all([SUPABASE_URL, SUPABASE_KEY]):
        log("[cumpleanos] faltan variables Supabase")
        return 0

    # 0. Importar desde Google Calendar si hay archivo
    importar_desde_google_calendar()

    hoy_ = hoy()
    todos = obtener_todos_cumpleanos()
    if not todos:
        log("[cumpleanos] sin registros activos")
        return 0

    log(f"[cumpleanos] {len(todos)} registros activos")

    # 1. EVENTOS DE HOY -> oración completa al canal
    eventos_hoy = [c for c in todos if coincide_hoy(c["fecha"], hoy_)]
    for c in eventos_hoy:
        texto = formatear_evento(c, "✨ <b>Hoy:</b> ")
        if texto:
            chat_destino = TELEGRAM_CHAT_ID
            if chat_destino and enviar_telegram(chat_destino, texto):
                log(f"[cumpleanos] EVENTO HOY: {c['nombre']} ({c['tipo']})")
            else:
                log(f"[cumpleanos] FALLO envío HOY: {c['nombre']}")

    # 2. RECORDATORIOS: 7 y 1 día ANTES (solo onomásticos)
    for dias in (7, 1):
        objetivo = fecha_mas_dias(hoy_, dias)
        for c in todos:
            if c["tipo"] != "onomastico":
                continue  # solo recordatorios para onomásticos
            if coincide_hoy(c["fecha"], objetivo):
                texto = formatear_recordatorio(c, dias)
                chat_destino = TELEGRAM_CHAT_ID
                if chat_destino and enviar_telegram(chat_destino, texto):
                    log(f"[cumpleanos] RECORDATORIO {dias}d: {c['nombre']}")
                else:
                    log(f"[cumpleanos] FALLO recordatorio {dias}d: {c['nombre']}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
