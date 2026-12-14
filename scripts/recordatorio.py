#!/usr/bin/env python3
"""Recordatorio 07:00 MX + onomásticos + fiestas de guardar (México).

- 07:00 MX: si no hay mensajes aprobados, avisa con enlace a revisar.html
- 07:00 MX: avisa de onomásticos y cumpleaños en 1 y 7 días (para que prepares oración)
- 07:00 MX: avisa de las próximas fiestas de guardar (misa obligatoria en México)
  según `scripts/fiestas.json`; días de aviso configurables 1-7 (incluye 0 = hoy)
- Solo se envía entre 06:00 y 11:00 MX; fuera de ventana se omite (el cron
  interno de GitHub a veces ejecuta de noche y una vez al día basta: guardia
  `recordatorio_ultimo` en preferencias).

Fiestas de precepto en México según las «Normas CEM a luz del Nuevo CDC»
(canon 1246 §2): domingos, 1 de enero, 12 de diciembre (Guadalupe),
25 de diciembre (Navidad) y Corpus Christi. La CEM lista además como NO de
precepto: 8 dic, 19 mar, 29 jun, 15 ago y 1 nov; Epifanía y Ascensión se
trasladan al domingo.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

TZ_MX = ZoneInfo("America/Mexico_City")  # hora del centro de México
CLAVE_ULTIMO = "recordatorio_ultimo"     # guardia anti-reenvío del día
VENTANA = (6, 11)  # solo avisar en la mañana MX; una corrida nocturna se omite
ARCHIVO_FIESTAS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "fiestas.json")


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


def cargar_fiestas() -> dict:
    """Lee `fiestas.json`: días de aviso (0-7) y lista de fiestas de guardar."""
    try:
        with open(ARCHIVO_FIESTAS, encoding="utf-8") as f:
            cfg = json.load(f)
        avisos = sorted({int(d) for d in cfg.get("avisos_dias", [1, 7])
                         if 0 <= int(d) <= 7}, reverse=True)
        return {"avisos_dias": avisos or [1],
                "fiestas": cfg.get("fiestas", [])}
    except Exception as e:
        log(f"[recordatorio] error leyendo fiestas.json: {e}")
        return {"avisos_dias": [1], "fiestas": []}


def pascua(anio: int) -> date:
    """Domingo de Pascua (algoritmo de Meeus/Jones/Butcher, gregoriano)."""
    a = anio % 19
    b, c = divmod(anio, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(anio, mes, dia)


def fecha_fiesta(f: dict, desde: date) -> date | None:
    """Próxima ocurrencia de la fiesta a partir de `desde` (inclusive)."""
    try:
        if f.get("corpus_christi"):
            # Corpus Christi = jueves, 60 días después del domingo de Pascua
            base = pascua(desde.year) + timedelta(days=60)
            if base < desde:
                base = pascua(desde.year + 1) + timedelta(days=60)
            return base
        mes, dia = int(f["mes"]), int(f["dia"])
        prox = date(desde.year, mes, dia)
        if prox < desde:
            prox = date(desde.year + 1, mes, dia)
        return prox
    except Exception as e:
        log(f"[recordatorio] fecha inválida en fiesta {f}: {e}")
        return None


def avisos_fiestas(hoy: date) -> list[str]:
    """Líneas HTML con las fiestas de guardar dentro de los días configurados."""
    cfg = cargar_fiestas()
    pendientes = []
    for f in cfg["fiestas"]:
        fecha = fecha_fiesta(f, hoy)
        if not fecha:
            continue
        d = (fecha - hoy).days
        if d not in cfg["avisos_dias"]:
            continue
        nombre = f.get("nombre", "Fiesta de guardar")
        cuando = "¡HOY es fiesta de guardar!" if d == 0 else (
            "mañana" if d == 1 else f"en {d} días")
        linea = f"  • 📅 <b>{fecha:%d/%m/%Y}</b> — {nombre} — {cuando}"
        if f.get("descripcion"):
            linea += f" · {f['descripcion']}"
        pendientes.append((fecha, linea))
    return [linea for _, linea in sorted(pendientes)]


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

    # 2. Fiestas de guardar (misa obligatoria en México) — ver fiestas.json
    fiestas = avisos_fiestas(hoy)
    if fiestas:
        lineas.append("\n⛪ <b>Fiestas de guardar próximas (misa obligatoria):</b>")
        lineas.extend(fiestas)

    # 3. Recordatorios onomásticos Y CUMPLEAÑOS (1 y 7 días)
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
