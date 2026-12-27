#!/usr/bin/env python3
"""Envía la oración para bendecir los alimentos (mañana / tarde / noche).

- Lee scripts/oraciones_comidas.json (banco curado con `texto`, `autor` y
  `fuente`: extractos de fuentes católicas con el crédito del autor).
- Selección: rotación lineal sin repetir hasta agotar el banco
  (`preferencias.oraciones_rotacion`); al agotar, recicla desde el inicio.
- Guardia anti-reenvío: `preferencias.oraciones_ultimo` guarda qué slots ya
  salieron hoy, para que un segundo disparo (cron externo + cron nativo de
  GitHub) no repita el mensaje.
- Tarjeta 1080×1350 (WhatsApp/Telegram) + variante Pinterest 1000×1500,
  con el crédito del autor y la fuente en la tarjeta y en el caption.
- Envío: SIEMPRE al canal + en privado a los suscriptores (claves
  `dudas_{chat_id}` u `oraciones_{chat_id}` con {"activo": true}).

Uso:
    python scripts/oraciones_diario.py [--slot mañana|tarde|noche] \
        [--fecha YYYY-MM-DD] [--solo-imagen]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from contador import dia_n
from generar import (ALTO, ALTO_PIN, ANCHO, ANCHO_PIN, BANDA_PIN, BANDA_Y,
                     FUENTE, FUENTE_ITALIC, FUENTE_SEMIBOLD, _color_temporada,
                     _dibujar_centrado, _fecha_larga, _fuente_corazon,
                     _separador, _svg_respaldario, generar_svg, log,
                     renderizar_svg)
from supabase_sync import subir_archivo

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

BASE = Path(__file__).resolve().parent.parent
BANCO = Path(__file__).resolve().parent / "oraciones_comidas.json"
CARPETA = BASE / "docs" / "oraciones"
TZ = ZoneInfo("America/Mexico_City")

CLAVE_ROTACION = "oraciones_rotacion"   # índice de rotación del banco
CLAVE_ULTIMO = "oraciones_ultimo"       # guardia anti-reenvío por slot

# slot -> (emoji, título para la tarjeta, color de identidad)
# Cada momento tiene su color para que el suscriptor distinga de un vistazo
# la oración de un saludo (que es el estilo vitral con banda blanca).
SLOTS = {
    "mañana": ("🌅", "Oración de la mañana", "#e8590c"),   # amanecer naranja
    "tarde": ("🌞", "Oración de la tarde", "#b45309"),     # sol de la tarde
    "noche": ("🌙", "Oración de la noche", "#312e81"),     # cielo nocturno
}
COLOR_FONDO = "#faf7f0"   # crema, distinto del blanco puro de los saludos

# escena fotográfica (prompt en inglés) según el momento del día
ESCENAS = {
    "mañana": ("a family around a wooden breakfast table with hands joined "
               "in grace, bread and fruit, warm morning sunlight through a "
               "window, cozy home"),
    "tarde": ("a simple family lunch table seen from above with fresh bread, "
              "soup and fruit, grateful hands about to bless the meal, warm "
              "afternoon light"),
    "noche": ("a quiet dinner table lit by a single candle, bread and wine, "
              "a family pausing in thanksgiving, warm evening light, peaceful"),
}


def headers() -> dict:
    return {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}


def hoy_mx() -> date:
    return datetime.now(TZ).date()


def slot_por_hora(hora: int) -> str:
    """Slot por defecto según la hora de México (si el llamador no lo pide)."""
    if 5 <= hora < 12:
        return "mañana"
    if 12 <= hora < 18:
        return "tarde"
    return "noche"


# ------------------------------------------------------------------ banco
def cargar_banco() -> list[dict]:
    try:
        datos = json.loads(BANCO.read_text(encoding="utf-8"))
    except Exception as e:
        log(f"[oraciones] no se pudo leer {BANCO.name}: {e}")
        return []
    validas = [d for d in datos
               if isinstance(d, dict) and (d.get("texto") or "").strip()]
    if len(validas) != len(datos):
        log(f"[oraciones] descartadas {len(datos) - len(validas)} sin texto")
    return validas


def _preferencia(clave: str) -> dict | None:
    """Lee una fila de `preferencias`. None = no se pudo consultar."""
    if not (SUPABASE_URL and SUPABASE_KEY):
        return None
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/preferencias?clave=eq.{clave}&select=valor",
            headers=headers(), timeout=30)
        if not r.ok:
            log(f"[oraciones] preferencia {clave} ilegible (HTTP {r.status_code})")
            return None
        filas = r.json()
    except Exception as e:
        log(f"[oraciones] preferencia {clave} ilegible: {e}")
        return None
    if not filas:
        return {}
    try:
        return json.loads(filas[0].get("valor") or "{}")
    except Exception:
        return {}


def _guardar_preferencia(clave: str, valor: dict) -> None:
    if not (SUPABASE_URL and SUPABASE_KEY):
        return
    try:
        r = requests.post(
            f"{SUPABASE_URL}/rest/v1/preferencias",
            headers={**headers(),
                     "Prefer": "return=minimal, resolution=merge-duplicates"},
            params={"on_conflict": "clave"},
            json={"clave": clave, "valor": json.dumps(valor, ensure_ascii=False)},
            timeout=30)
        if not r.ok:
            log(f"[oraciones] no se pudo guardar {clave}: {r.status_code} "
                f"{r.text[:160]}")
    except Exception as e:
        log(f"[oraciones] error guardando {clave}: {e}")


def elegir(banco: list[dict], fecha: str, slot: str) -> tuple[dict, bool] | None:
    """Oración del slot: rotación sin repetir. None = ya enviado hoy."""
    estado = _preferencia(CLAVE_ULTIMO)
    if estado is None:
        # Sin estado verificable NO se envía (mejor una tarde que un duplicado).
        log("[oraciones] sin estado verificable; se omite el envío")
        return None
    if estado.get("fecha") == fecha and slot in (estado.get("slots") or []):
        log(f"[oraciones] {slot} ya enviado hoy ({fecha}); nada que hacer")
        return None

    rot = 0
    pref = _preferencia(CLAVE_ROTACION)
    if pref:
        try:
            rot = int(pref.get("indice") or 0)
        except (TypeError, ValueError):
            rot = 0
    oracion = banco[rot % len(banco)]
    return oracion, True


def rotar() -> None:
    """Avanza la rotación tras un envío exitoso (sin repetir hasta agotar)."""
    pref = _preferencia(CLAVE_ROTACION) or {}
    try:
        n = int(pref.get("indice") or 0)
    except (TypeError, ValueError):
        n = 0
    _guardar_preferencia(CLAVE_ROTACION, {"indice": n + 1})


def marcar_enviado(fecha: str, slot: str) -> None:
    estado = _preferencia(CLAVE_ULTIMO) or {}
    if estado.get("fecha") != fecha:
        estado = {"fecha": fecha, "slots": []}
    slots = list(estado.get("slots") or [])
    if slot not in slots:
        slots.append(slot)
    _guardar_preferencia(CLAVE_ULTIMO, {"fecha": fecha, "slots": slots})


def suscriptores() -> list[int]:
    """chat_ids con suscripción activa (dudas_* u oraciones_*)."""
    chats: set[int] = set()
    for patron in ("dudas_*", "oraciones_*"):
        try:
            r = requests.get(
                f"{SUPABASE_URL}/rest/v1/preferencias?clave=like.{patron}"
                "&select=clave,valor",
                headers=headers(), timeout=30)
            r.raise_for_status()
        except Exception as e:
            log(f"[oraciones] error leyendo suscriptores {patron}: {e}")
            continue
        for row in r.json():
            try:
                valor = json.loads(row.get("valor") or "{}")
            except Exception:
                continue
            if valor.get("activo"):
                try:
                    chats.add(int(str(row["clave"]).split("_", 1)[1]))
                except (ValueError, IndexError):
                    continue
    return sorted(chats)


# ------------------------------------------------------------------ imagen
def _prompt(slot: str) -> str:
    escena = ESCENAS.get(slot, ESCENAS["mañana"])
    return ("Photograph, cinematic devotional scene: " + escena
            + ", theme of thanking God for the food. Deep blue starry sky "
            "visible through a window, warm golden light, reverent and serene "
            "mood, natural photo, shallow depth of field, vertical "
            "composition. Absolutely no typography, no words, no letters, no "
            "caption, no poster, no logo, no watermark.")


def pedir_ia(prompt: str, semilla: int, intentos: int = 2):
    """Escena fotográfica gratis (Pollinations). None si no hay suerte."""
    from urllib.parse import quote
    from PIL import Image

    semilla = int(semilla) % 2147483648
    url = ("https://image.pollinations.ai/prompt/" + quote(prompt)
           + f"?width={ANCHO}&height={ALTO}&nologo=true&model=flux&seed={semilla}")
    for i in range(intentos):
        try:
            r = requests.get(url, timeout=150)
            tipo = r.headers.get("content-type", "")
            if r.ok and tipo.startswith("image") and len(r.content) > 20000:
                img = Image.open(io.BytesIO(r.content)).convert("RGB")
                log(f"[oraciones/ia] escena lista ({img.size[0]}×{img.size[1]}, "
                    f"intento {i + 1})")
                return img
            log(f"[oraciones/ia] intento {i + 1}: HTTP {r.status_code} "
                f"({tipo or 'sin tipo'})")
        except Exception as e:
            log(f"[oraciones/ia] intento {i + 1}: {e}")
        if i < intentos - 1:
            time.sleep(45)
    log("[oraciones/ia] sin escena; se usa la tarjeta vitral")
    return None


def _rgb(hex_color: str) -> tuple:
    h = (hex_color or "#000000").lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def componer_oracion(img, datos: dict, ancho: int = ANCHO, alto: int = ALTO,
                     banda: int = BANDA_Y):
    """Tarjeta «Bendición de alimentos»: cabecera de color + foto + oración.

    Identidad propia para no confundirla con un saludo (que usa arte vitral,
    banda blanca y la invitación al canal): aquí hay cabecera con el color
    del momento del día, fondo crema y pie de dos líneas sin el «Únete a mi
    canal». ancho/alto/banda permiten la variante Pinterest (1000×1500).
    """
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    color = datos.get("color_slot", "#312e81")
    cabecera = round(alto * 0.0815)          # 110 en 1350 · 122 en 1500
    lienzo = Image.new("RGB", (ancho, alto), COLOR_FONDO)
    draw = ImageDraw.Draw(lienzo)

    # 1) Cabecera de color: nombre del proyecto + momento del día
    draw.rectangle([0, 0, ancho, cabecera], fill=color)
    font_cab = ImageFont.truetype(str(FUENTE_SEMIBOLD), 42)
    font_sub = ImageFont.truetype(str(FUENTE), 26)
    _dibujar_centrado(draw, "BENDICIÓN DE ALIMENTOS", font_cab, 12,
                      (255, 255, 255), ancho - 80, interlineado=1.0,
                      ancho=ancho)
    _dibujar_centrado(draw, datos.get("saludo", ""), font_sub,
                      round(cabecera * 0.62), (255, 240, 225), ancho - 80,
                      interlineado=1.0, ancho=ancho)

    # 2) Foto recortada al hueco entre cabecera y banda de texto
    hueco = banda - cabecera
    try:
        foto = ImageOps.fit(img.convert("RGB"), (ancho, hueco),
                            method=Image.LANCZOS, centering=(0.5, 0.42))
        lienzo.paste(foto, (0, cabecera))
    except Exception as e:
        log(f"[oraciones] no se pudo recortar la foto ({e}); queda color liso")
        draw = ImageDraw.Draw(lienzo)

    margen = 70
    ancho_max = ancho - 2 * margen
    y = banda + 40
    font_mensaje = ImageFont.truetype(str(FUENTE), 34)
    font_autor = ImageFont.truetype(str(FUENTE), 26)
    font_fecha = ImageFont.truetype(str(FUENTE), 24)
    font_pie = ImageFont.truetype(str(FUENTE_ITALIC), 22)

    # 3) La oración (texto principal, hasta ~7 líneas)
    y = _dibujar_centrado(draw, datos.get("mensaje", ""), font_mensaje, y,
                          (55, 65, 81), ancho_max, alto_max=340,
                          interlineado=1.3, ancho=ancho)
    y += 14
    _separador(draw, y, ancho)
    y += 22

    # 4) Crédito del autor
    autor = (datos.get("autor") or "").strip()
    if autor:
        y = _dibujar_centrado(draw, f"— {autor}", font_autor, y,
                              (75, 85, 99), ancho_max, interlineado=1.25,
                              ancho=ancho)

    # 5) Fecha
    y = _dibujar_centrado(draw, datos.get("fecha_larga", ""), font_fecha, y,
                          (156, 163, 175), ancho_max, interlineado=1.2,
                          ancho=ancho)

    # 6) Pie propio (dos líneas, SIN la invitación al canal de los saludos)
    dia = datos.get("dia_n")
    linea1 = f"Bendición de alimentos · Día {dia}" if dia \
        else "Bendición de alimentos"
    w1 = draw.textlength(linea1, font=font_pie)
    draw.text(((ancho - w1) / 2, alto - 116), linea1, font=font_pie,
              fill=_rgb(color))
    linea2 = "Un paso diario con Jesús · WhatsApp y Telegram"
    w2 = draw.textlength(linea2, font=font_pie)
    draw.text(((ancho - w2) / 2, alto - 80), linea2, font=font_pie,
              fill=(100, 110, 125))
    return lienzo


def generar_tarjetas(fecha: str, slot: str, oracion: dict,
                     solo: bool = False) -> tuple[Path | None, Path | None]:
    """Genera la tarjeta 1080×1350 y la variante Pinterest 1000×1500."""
    _emoji, titulo, _color = SLOTS[slot]  # el emoji solo va en el caption
    datos = {                             # (la fuente no lo trae)
        "saludo": titulo,
        "mensaje": oracion["texto"].strip(),
        "autor": oracion.get("autor", ""),
        "fecha_larga": _fecha_larga(fecha),
        "dia_n": dia_n(date.fromisoformat(fecha)),
        "color_slot": SLOTS[slot][2],
    }
    color = _color_temporada("tiempo ordinario", "")
    semilla = int(hashlib.md5(f"{fecha}{slot}".encode()).hexdigest()[:8], 16)

    # 1) Fondo: escena IA con respaldo vitral (el saludo nunca queda sin arte)
    arte = None
    try:
        arte = pedir_ia(_prompt(slot), semilla)
    except Exception as e:
        log(f"[oraciones] arte IA falló ({e}); se usa vitral")
    if arte is None:
        try:
            svg = generar_svg("bendeción de los alimentos sobre la mesa, "
                              "pan y frutas", "tiempo ordinario", color)
            arte = renderizar_svg(svg, respaldo=_svg_respaldario(color))
        except Exception as e:
            log(f"[oraciones] vitral falló ({e}); no hay tarjeta")
            return None, None

    carpeta = CARPETA / fecha
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{slot}.png"
    ruta_pin = carpeta / f"{slot}-pinterest.png"
    try:
        componer_oracion(arte, datos).save(ruta, optimize=True)
        log(f"[oraciones] tarjeta {slot}: {ruta}")
    except Exception as e:
        log(f"[oraciones] no se pudo componer {slot}: {e}")
        ruta = None
    try:
        componer_oracion(arte, datos, ancho=ANCHO_PIN, alto=ALTO_PIN,
                         banda=BANDA_PIN).save(ruta_pin, optimize=True)
        log(f"[oraciones] tarjeta pinterest {slot}: {ruta_pin}")
    except Exception as e:
        log(f"[oraciones] no se pudo componer pinterest {slot}: {e}")
        ruta_pin = None
    if solo:
        return ruta, ruta_pin
    # jpg ligero para Telegram/WhatsApp y para Storage (Pinterest)
    if ruta:
        try:
            from PIL import Image
            Image.open(ruta).convert("RGB").save(
                carpeta / f"{slot}.jpg", quality=85, optimize=True)
        except Exception as e:
            log(f"[oraciones] jpg {slot}: {e}")
    return ruta, ruta_pin


def subir_storage(fecha: str, slot: str, ruta, ruta_pin) -> None:
    """Sube el jpg + el pin al bucket para publicarlos (Pinterest/API)."""
    if not (SUPABASE_URL and SUPABASE_KEY):
        return
    for ruta_, destino, ctype in (
        (ruta and ruta.with_suffix(".jpg"), f"oraciones/{fecha}/{slot}.jpg",
         "image/jpeg"),
        (ruta_pin, f"oraciones/{fecha}/{slot}-pinterest.png", "image/png"),
    ):
        if not ruta_ or not Path(ruta_).exists():
            continue
        try:
            url = subir_archivo(destino, Path(ruta_).read_bytes(), ctype)
            log(f"[oraciones] storage {destino} → {url}")
        except Exception as e:
            log(f"[oraciones] storage {destino} falló: {e}")


def actualizar_indice(fecha: str, slot: str, oracion: dict,
                      ruta: Path | None) -> None:
    """Actualiza docs/oraciones/indice.json (lo lee revisar.html)."""
    indice_path = CARPETA / "indice.json"
    try:
        entradas = json.loads(indice_path.read_text(encoding="utf-8"))
        if not isinstance(entradas, list):
            entradas = []
    except Exception:
        entradas = []
    entradas = [e for e in entradas
                if not (e.get("fecha") == fecha and e.get("slot") == slot)]
    entrada = {
        "fecha": fecha,
        "slot": slot,
        "titulo": SLOTS[slot][1],
        "color": SLOTS[slot][2],
        "texto": (oracion.get("texto") or "").strip(),
        "autor": (oracion.get("autor") or "").strip(),
        "fuente": (oracion.get("fuente") or "").strip(),
    }
    if ruta and Path(ruta).exists():
        # ruta relativa a docs/ (así la carga revisar.html)
        entrada["imagen"] = str(Path(ruta).relative_to(CARPETA.parent))
    entradas.append(entrada)
    entradas.sort(key=lambda e: (e.get("fecha", ""), e.get("slot", "")),
                  reverse=True)
    CARPETA.mkdir(parents=True, exist_ok=True)
    indice_path.write_text(
        json.dumps(entradas[:90], ensure_ascii=False, indent=2),
        encoding="utf-8")
    log(f"[oraciones] índice actualizado ({len(entradas[:90])} entradas)")


# ------------------------------------------------------------------ envío
def caption(fecha: str, slot: str, oracion: dict) -> str:
    emoji, titulo, _color = SLOTS[slot]
    texto = oracion["texto"].strip()
    autor = (oracion.get("autor") or "").strip()
    fuente = (oracion.get("fuente") or "").strip()
    lineas = [f"{emoji} <b>Bendición de alimentos</b>", f"<i>{titulo}</i>", "",
              texto, ""]
    if autor:
        lineas.append(f"✨ {autor}")
    if fuente:
        lineas.append(f'📖 <a href="{fuente}">Fuente</a>')
    lineas += ["", "🤲 Un paso diario con Jesús · comparte con quien amas"]
    pie = "\n".join(lineas)
    return pie if len(pie) <= 1024 else pie[:1018] + "…"


def enviar(chat_id: str | int, texto: str, imagen: Path | None) -> bool:
    if not TELEGRAM_TOKEN:
        log("[oraciones] falta TELEGRAM_BOT_TOKEN")
        return False
    if imagen and imagen.exists():
        try:
            with imagen.open("rb") as foto:
                r = requests.post(
                    f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto",
                    data={"chat_id": chat_id, "caption": texto,
                          "parse_mode": "HTML"},
                    files={"photo": (imagen.name, foto, "image/png")},
                    timeout=90)
            if r.ok:
                return True
            log(f"[oraciones] sendPhoto a {chat_id} falló: {r.status_code} "
                f"{r.text[:160]}")
        except Exception as e:
            log(f"[oraciones] error enviando imagen a {chat_id}: {e}")
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": chat_id, "text": texto, "parse_mode": "HTML"},
            timeout=30)
        return r.ok
    except Exception as e:
        log(f"[oraciones] error enviando a {chat_id}: {e}")
        return False


def limpiar_viejas() -> None:
    """Borra tarjetas de más de 30 días (como el historial de saludos)."""
    if not CARPETA.exists():
        return
    hoy = hoy_mx()
    for carpeta in CARPETA.iterdir():
        if not carpeta.is_dir():
            continue
        try:
            d = datetime.strptime(carpeta.name, "%Y-%m-%d").date()
        except ValueError:
            continue
        if (hoy - d).days > 30:
            for f in carpeta.iterdir():
                f.unlink(missing_ok=True)
            try:
                carpeta.rmdir()
            except OSError:
                pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--slot", default="", choices=[""] + list(SLOTS),
                        help="momento del día (por defecto, según la hora MX)")
    parser.add_argument("--fecha", default="", help="YYYY-MM-DD (hoy en MX)")
    parser.add_argument("--solo-imagen", action="store_true",
                        help="generar las tarjetas sin enviar nada")
    args = parser.parse_args()

    fecha_obj = date.fromisoformat(args.fecha) if args.fecha else hoy_mx()
    fecha = fecha_obj.isoformat()
    slot = args.slot or slot_por_hora(datetime.now(TZ).hour)

    banco = cargar_banco()
    if not banco:
        log("[oraciones] banco vacío; nada que enviar")
        return 1

    if args.solo_imagen:
        # Prueba local sin Supabase: oración determinista por fecha+slot.
        n = int(hashlib.md5(f"{fecha}{slot}".encode()).hexdigest()[:8], 16)
        oracion = banco[n % len(banco)]
    else:
        elegida = elegir(banco, fecha, slot)
        if elegida is None:
            return 0
        oracion = elegida[0]

    log(f"[oraciones] {fecha} {slot}: «{oracion['texto'][:60]}…» — "
        f"{oracion.get('autor', '')}")
    ruta, ruta_pin = generar_tarjetas(fecha, slot, oracion,
                                      solo=args.solo_imagen)
    if args.solo_imagen:
        print(f"{slot}: {ruta}")
        print(f"{slot}-pinterest: {ruta_pin}")
        return 0

    if not all([SUPABASE_URL, SUPABASE_KEY, TELEGRAM_TOKEN]):
        log("[oraciones] faltan variables de entorno; solo se generó la tarjeta")
        return 0

    subir_storage(fecha, slot, ruta, ruta_pin)

    texto = caption(fecha, slot, oracion)
    foto = ruta.with_suffix(".jpg") if ruta and ruta.exists() else ruta

    # 1. Canal (siempre)
    ok_canal = False
    if TELEGRAM_CHAT_ID and enviar(TELEGRAM_CHAT_ID, texto, foto):
        log("[oraciones] enviado al canal ✅")
        ok_canal = True
    else:
        log("[oraciones] FALLO envío al canal")

    # 2. Suscriptores (en privado)
    chats = suscriptores()
    ok_priv = 0
    for chat in chats:
        if enviar(chat, texto, foto):
            ok_priv += 1
        else:
            log(f"[oraciones] FALLO suscriptor {chat}")
    log(f"[oraciones] suscriptores: {ok_priv}/{len(chats)} ✅")

    # 3. Éxito real → avanza la rotación y sella el slot de hoy
    if ok_canal or ok_priv:
        rotar()
        marcar_enviado(fecha, slot)
        actualizar_indice(fecha, slot, oracion, ruta)
    else:
        log("[oraciones] nada llegó; el slot queda pendiente de reintento")
        return 1
    limpiar_viejas()
    return 0


if __name__ == "__main__":
    sys.exit(main())
