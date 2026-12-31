#!/usr/bin/env python3
"""Short vertical (1080×1920) para YouTube a partir del audio del día.

Dos modos:
  completo (por defecto): fondo vertical de Pixabay rotado por tema+fecha con
    Ken Burns · velo superior/inferior · título, fecha, pie y CTA fijos ·
    cita a pantalla completa · música de fondo · subtítulos tipo créditos.
  tarjeta: diseño anterior con el arte de la tarjeta del día centrado.

Subtítulos: letra constante, 2–4 palabras por cuadro, sincronizados con las
marcas de palabra de edge-tts (estilo 'fijos' o 'creditos').

Uso:
    python scripts/short_youtube.py [--fecha YYYY-MM-DD] [--tipo lectura|salmo|evangelio|santo]
                                    [--modo-fondo completo|tarjeta] [--fondo NOMBRE]
                                    [--musica NOMBRE|ninguna] [--vol-musica 0.10]
                                    [--subtitulos fijos|creditos] [--salida RUTA.mp4]
Salida por defecto: shorts/<fecha>-<tipo>.mp4
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from generar_audio import VOZ, texto_mensaje

TZ = ZoneInfo("America/Mexico_City")
BASE = Path(__file__).resolve().parent.parent
HIST = BASE / "docs" / "historial"
ASSETS = BASE / "assets"
FUENTE = ASSETS / "fuente.ttf"
FUENTE_BOLD = ASSETS / "fuente-bold.ttf"
FONDOS = ASSETS / "fondos"
MUSICA = ASSETS / "musica"

# Fondos verticales de Pixabay (sin texto integrado; ver docs/musica-licencias.md).
# Se agrupan por tema litúrgico y se rota de forma determinista por fecha.
FONDOS_POR_TEMA: dict[str, tuple[str, ...]] = {
    "evangelio": (
        "pix-evangelio-1.png", "pix-evangelio-2.jpg",
        "pix-evangelio-3.png", "pix-evangelio-4.jpg",
    ),
    "santo": (
        "pix-santo-1.jpg", "pix-santo-2.jpg",
    ),
    "lectura": (
        "pix-lectura-1.jpg", "pix-lectura-2.png", "pix-lectura-3.png",
    ),
    "salmo": (
        "pix-salmo-1.jpg", "pix-salmo-2.jpg", "pix-salmo-3.jpg",
    ),
}

# Pistas de Pixabay (libres de derechos, ver docs/musica-licencias.md).
# Se rota una pista por día, de forma independiente del fondo.
MUSICA_PISTAS: tuple[str, ...] = (
    "arizonaguide-moses-and-the-hebrews-411010.mp3",
    "thykingdomcame-betsabe-549915.mp3",
    "vishiv-the-everlasting-light-the-song-of-jews-376772.mp3",
    "welbornworks-ancientone-460584.mp3",
    "welbornworks-burdens-of-zipporah-461257.mp3",
    "wrenwest25-the-jewish-king-450122.mp3",
)
VOL_MUSICA = 0.10           # música normalizada a -37 LUFS (~18 dB bajo la voz)
FADE_MUSICA_ENTRADA = 1.2
FADE_MUSICA_SALIDA = 1.5

ANCHO, ALTO = 1080, 1920      # vertical 9:16 (Shorts / Reels / TikTok)
DESPLAZA_ARTE = 100           # sube el arte p/ dejar sitio a los subtítulos
AVISO_SEGUNDOS = 58           # Shorts clásico: 60 s
GANCHO_FOTOGRAMAS = 90        # zoom del gancho: 3 s a 30 fps
CTA_SEG = 4                   # aviso final «suscríbete»
CITA_SEG = 5                  # duración de la cita a pantalla completa
SUB_MAX_PALABRAS = 4          # subtítulos de 2–4 palabras por cuadro
SUB_GAP = 0.6                 # pausa (s) que corta un cuadro
SUB_MARGEN_INF = 170          # los subtítulos viven en el tercio inferior

# Voz del video. Vacío = usar el MP3 guardado (misma voz que Telegram).
# Por defecto Jorge Neural para el Short; Telegram conserva su voz actual.
VOZ_VIDEO = os.environ.get("VOZ_VIDEO", "es-MX-JorgeNeural")

CTA_VIDEO = ("Si este mensaje te bendijo, dale like, suscríbete al canal "
             "y comparte")

LIBROS = {
    # Antiguo Testamento
    "Gn": "Génesis", "Ex": "Éxodo", "Lv": "Levítico", "Nm": "Números",
    "Dt": "Deuteronomio", "Jos": "Josué", "Jue": "Jueces", "Rt": "Rut",
    "1S": "Primer libro de Samuel", "2S": "Segundo libro de Samuel",
    "1R": "Primer libro de Reyes", "2R": "Segundo libro de Reyes",
    "1Cr": "Primera libro de Crónicas", "2Cr": "Segundo libro de Crónicas",
    "Esd": "Esdras", "Neh": "Nehemías", "Ester": "Ester", "Job": "Job",
    "Sal": "Salmo", "Prv": "Proverbios", "Ecl": "Eclesiastés",
    "Cnt": "Cantares", "Is": "Isaías", "Jer": "Jeremías",
    "Lm": "Lamentaciones", "Ez": "Ezequiel", "Dn": "Daniel", "Os": "Oseas",
    "Jl": "Joel", "Am": "Amós", "Abd": "Abdías", "Jon": "Jonás",
    "Mq": "Miqueas", "Na": "Nahúm", "Hab": "Habacuc", "Sof": "Sofonías",
    "Ag": "Hageo", "Zac": "Zacarías", "Ml": "Malaquías",
    # Nuevo Testamento
    "Mt": "Mateo", "Mc": "Marcos", "Lc": "Lucas", "Jn": "Juan",
    "Hch": "Hechos de los Apóstoles", "Rm": "Romanos",
    "1Co": "Primera carta a los Corintios",
    "2Co": "Segunda carta a los Corintios", "Gl": "Gálatas", "Ef": "Efesios",
    "Fl": "Filipenses", "Col": "Colosenses",
    "1Ts": "Primera carta a los Tesalonicenses",
    "2Ts": "Segunda carta a los Tesalonicenses", "1Tm": "Primera carta a Timoteo",
    "2Tm": "Segunda carta a Timoteo", "Tit": "Tito", "Flm": "Filemón",
    "Heb": "Hebreos", "Stg": "Santiago", "1P": "Primera carta de San Pedro",
    "2P": "Segunda carta de San Pedro", "1Jn": "Primera carta de San Juan",
    "2Jn": "Segunda carta de San Juan", "3Jn": "Tercera carta de San Juan",
    "Jud": "Judas", "Ap": "Apocalipsis",
}
EVANGELISTAS = ("Mateo", "Marcos", "Lucas", "Juan")


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _altura_imagen(ruta: Path) -> int:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=height", "-of", "csv=p=0", str(ruta)],
        capture_output=True, text=True)
    try:
        return int(r.stdout.strip())
    except ValueError:
        return 1350


def detectar_arte(ruta: Path) -> int:
    """Altura de la zona de arte de la tarjeta (hasta el panel de texto).

    El video muestra solo el arte: el texto de la tarjeta se descarta para
    que no contradiga lo que dicen los subtítulos.
    """
    try:
        from PIL import Image
        im = Image.open(ruta).convert("L")
    except Exception as e:
        h = _altura_imagen(ruta)
        log(f"[short] no se pudo analizar la tarjeta ({e}); "
            f"arte = 55 % ({int(h * 0.55)} px)")
        return int(h * 0.55)
    w, h = im.size
    px = im.load()
    paso = max(w // 135, 1)
    for y in range(h // 3, h):
        blancos = sum(1 for x in range(0, w, paso) if px[x, y] >= 249)
        if blancos > (len(range(0, w, paso))) * 0.97:
            # confirmar ~30 filas blancas seguidas (panel, no reflejo)
            seg = sum(
                1 for yy in range(y, min(y + 30, h))
                if sum(1 for x in range(0, w, paso) if px[x, yy] >= 249)
                > len(range(0, w, paso)) * 0.97)
            if seg >= 25:
                return y
    log("[short] no se detectó panel de texto; arte = 55 % de la tarjeta")
    return int(h * 0.55)


def velo_png(ruta: Path, ancho: int = ANCHO, alto: int = ALTO) -> None:
    """Velo a pantalla completa: degradado arriba (título) y abajo (subtítulos)."""
    from PIL import Image

    fila = Image.new("RGBA", (1, alto), (0, 0, 0, 0))
    px = fila.load()
    for y in range(alto):
        if y < 520:
            a = int(165 * ((1 - y / 519) ** 1.5))
        elif y > 1100:
            a = int(205 * (((y - 1100) / (alto - 1101)) ** 1.35))
        else:
            a = 0
        px[0, y] = (0, 0, 0, a)
    fila.resize((ancho, alto)).save(ruta)


def elegir_fondo(fecha: str, tipo: str, fondo: str = "") -> Path:
    """Fondo 9:16 del día. Explícito, o rotación temática determinista."""
    if fondo:
        ruta = Path(fondo)
        if not ruta.exists():
            ruta = FONDOS / fondo
        if not ruta.exists():
            raise FileNotFoundError(f"no existe el fondo {fondo}")
        return ruta
    grupo = FONDOS_POR_TEMA.get(tipo, FONDOS_POR_TEMA["evangelio"])
    dia = int(random.Random(f"{fecha}-{tipo}").randrange(len(grupo)))
    return FONDOS / grupo[dia]


def elegir_musica(fecha: str, musica: str = "") -> Path | None:
    """Pista de Pixabay del día (o la indicada; 'ninguna' desactiva)."""
    if musica == "ninguna" or musica == "no":
        return None
    if musica:
        ruta = Path(musica)
        if not ruta.exists():
            ruta = MUSICA / musica
        if not ruta.exists():
            raise FileNotFoundError(f"no existe la música {musica}")
        return ruta
    nombre = MUSICA_PISTAS[int(random.Random(f"musica-{fecha}").randrange(
        len(MUSICA_PISTAS)))]
    ruta = MUSICA / nombre
    return ruta if ruta.exists() else None


def duracion_mp3(archivo: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(archivo)],
        capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


# ------------------------------------------------------- texto del video
def hablar_referencia(tipo: str, ref: str) -> str:
    """«Mt 10,17-22» → «Evangelio según San Mateo 10,17-22» (según tipo)."""
    segs: list[str] = []
    for p in ref.split(";"):
        p = p.strip()
        if not p:
            continue
        m = re.match(r"(\d?[A-Za-zÁÉÍÓÚáéíóúñ]+)\s+(.*)", p)
        if m and m.group(1) in LIBROS:
            nombre, resto = LIBROS[m.group(1)], m.group(2).strip()
            if tipo == "evangelio":
                if nombre in EVANGELISTAS:
                    segs.append(f"Evangelio según San {nombre} {resto}".strip())
                else:
                    segs.append(f"Evangelio de {nombre} {resto}".strip())
            elif tipo == "salmo" and m.group(1) == "Sal":
                segs.append(f"Salmo {resto}".strip())
            else:
                segs.append(f"{nombre} {resto}".strip())
        else:
            segs.append(p)
    cuerpo = " y ".join(segs)
    if tipo in ("lectura", "santo"):
        return f"Lectura: {cuerpo}"
    return cuerpo


def texto_video(msg: dict) -> str:
    """Texto hablado del Short: como el de Telegram, pero con nombres de
    libros completos y CTA final en lugar de la firma."""
    partes = [
        msg.get("encabezado") or "Buenos días familia y amigos",
        (msg.get("cuerpo") or "").strip(),
    ]
    if msg.get("referencia"):
        partes.append(hablar_referencia(msg.get("tipo", "lectura"),
                                        msg["referencia"]))
    partes.append(msg.get("cierre") or "Bendecido día para todos")
    partes.append(CTA_VIDEO)
    return (". ".join(p.strip().rstrip(".") for p in partes
                      if p and p.strip()) + ".")


def envolver(texto: str, ancho: int = 30) -> list[str]:
    """Parte el versículo en líneas de ~30 caracteres para la cita."""
    lineas, act = [], ""
    for p in texto.split():
        if act and len(act) + len(p) + 1 > ancho:
            lineas.append(act)
            act = p
        else:
            act = f"{act} {p}".strip()
    if act:
        lineas.append(act)
    return lineas


# ------------------------------------------------------------ subtítulos
async def _sintetizar(texto: str, mp3: Path,
                      voz: str) -> list[dict]:
    """Sintetiza el audio y devuelve las marcas de palabra (inicio/dur en s)."""
    import edge_tts

    comm = edge_tts.Communicate(texto, voz, rate="+0%", volume="+0%",
                                boundary="WordBoundary")
    eventos: list[dict] = []
    with open(mp3, "wb") as f:
        async for chunk in comm.stream():
            tipo = str(chunk.get("type", ""))
            if tipo == "audio":
                f.write(chunk["data"])
            elif tipo == "WordBoundary":
                eventos.append({
                    "palabra": chunk.get("text", ""),
                    "inicio": chunk["offset"] / 1e7,
                    "dur": chunk.get("duration", 0) / 1e7,
                })
    return eventos


def obtener_audio_palabras(carpeta: Path, tipo: str, meta: dict,
                           audio_base: Path) -> tuple[list[dict] | None, Path]:
    """Audio + marcas de palabra para el video.

    · VOZ_VIDEO definido → re-sintetiza SIEMPRE con esa voz (el video tiene
      voz propia; Telegram sigue usando su MP3 guardado).
    · sin VOZ_VIDEO → usa <tipo>.palabras.json + MP3 original, y si no
      existen las marcas, re-sintetiza audio y marcas juntos.
    """
    msg = next((m for m in meta.get("mensajes", [])
                if m.get("tipo") == tipo), None)
    if not msg:
        return None, audio_base

    voz = VOZ_VIDEO or VOZ
    if not VOZ_VIDEO:
        ruta = carpeta / f"{tipo}.palabras.json"
        if ruta.exists():
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            if datos:
                return datos, audio_base

    tmp = Path(tempfile.mkdtemp(prefix="short_")) / f"{tipo}.mp3"
    try:
        eventos = asyncio.run(
            _sintetizar(texto_video(msg) if VOZ_VIDEO else texto_mensaje(msg),
                        tmp, voz))
    except Exception as e:
        if VOZ_VIDEO:
            log(f"[short] falló la síntesis con {voz} ({e}); "
                f"uso el MP3 guardado")
            return obtener_audio_palabras_sin_voz(carpeta, tipo, audio_base)
        log(f"[short] no se pudieron generar marcas de palabra ({e}); "
            f"sin subtítulos")
        return None, audio_base
    if not eventos:
        log("[short] edge-tts no devolvió marcas de palabra; sin subtítulos")
        return None, audio_base
    log(f"[short] audio sintetizado con {voz} · {len(eventos)} marcas")
    return eventos, tmp


def obtener_audio_palabras_sin_voz(carpeta: Path, tipo: str,
                                   audio_base: Path) -> tuple[
                                       list[dict] | None, Path]:
    ruta = carpeta / f"{tipo}.palabras.json"
    if ruta.exists():
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        if datos:
            return datos, audio_base
    return None, audio_base


def cerrar_frase(palabra: str) -> bool:
    return palabra.rstrip("\"'»”").endswith((".", ",", ";", ":", "!", "?",
                                             "…", "¡", "¿"))


def agrupar_cues(eventos: list[dict]) -> list[tuple[float, float, list[str]]]:
    """Agrupa las marcas en cuadros de 2–4 palabras (2–4 por pantalla)."""
    cues: list[tuple[float, float, list[str]]] = []
    act: list[dict] = []
    t0 = t1 = 0.0
    for ev in eventos:
        ini, dur = ev["inicio"], ev["dur"]
        if act:
            llega_4 = len(act) >= SUB_MAX_PALABRAS
            pausa = ini - t1 > SUB_GAP
            punto = cerrar_frase(act[-1]["palabra"]) and len(act) >= 2
            if llega_4 or pausa or punto:
                cues.append((t0, t1, [x["palabra"] for x in act]))
                act = []
        if not act:
            t0 = ini
        act.append(ev)
        t1 = ini + dur
    if act:
        cues.append((t0, t1, [x["palabra"] for x in act]))

    # El cuadro no debe pisar al siguiente: el fin es el inicio del próximo.
    salida = []
    for i, (a, b, txt) in enumerate(cues):
        fin = b + 0.08
        if i + 1 < len(cues):
            fin = min(fin, cues[i + 1][0] - 0.02)
        salida.append((a, max(fin, a + 0.3), txt))
    return salida


def escribir_ass(cues: list[tuple[float, float, list[str]]],
                 ruta: Path, modo: str = "fijos",
                 duracion: float = 0.0) -> None:
    """Subtítulos con letra constante: Lato, 66 px.

    modo='fijos'    → anclados en el tercio inferior (estilo actual).
    modo='creditos' → fluyen hacia arriba a velocidad constante (60 px/s),
                      pasando por la zona de lectura justo al pronunciarse.
    """

    def ts(s: float) -> str:
        s = max(s, 0.0)
        h = int(s // 3600)
        m = int(s % 3600 // 60)
        return f"{h}:{m:02d}:{s % 60:05.2f}"

    lineas = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {ANCHO}",
        f"PlayResY: {ALTO}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        # letra constante: mismo estilo en todo el vídeo (letra blanca,
        # contorno negro, sin tocar el arte de arriba)
        f"Style: Sub,Lato,66,&H00FFFFFF,&H000000FF,&H00000000,&H96000000,"
        f"1,0,0,0,100,100,0,0,1,4,1,2,40,40,{SUB_MARGEN_INF},1",
        # variante créditos: centrada (alignment 5) para desplazarse con \\move
        "Style: Cred,Lato,66,&H00FFFFFF,&H000000FF,&H00000000,&H96000000,"
        "1,0,0,0,100,100,0,0,1,4,1,5,40,40,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text",
    ]

    def escapar(t: str) -> str:
        return t.replace("\\", "/").replace("{", "(").replace("}", ")")

    if modo == "creditos":
        # movimiento continuo: cada cue atraviesa el punto de lectura
        # (SLOT) en el instante medio de su pronunciación, acotado a una
        # banda [TOPE_SUP, TOPE_INF] para no pisar el pie ni el título
        vel, slot, ventana = 55.0, 1660.0, 1.2
        tope_sup, tope_inf = 1540.0, 1760.0

        def banda(y: float) -> float:
            return max(tope_sup, min(tope_inf, y))

        for a, b, txt in cues:
            t0 = max(0.0, a - ventana)
            t1 = min(duracion, b + ventana) if duracion else b + ventana
            if t1 <= t0:
                t1 = t0 + 0.5
            mid = (a + b) / 2
            y0 = banda(slot + vel * (mid - t0))
            y1 = banda(slot + vel * (mid - t1))
            linea = escapar(" ".join(txt))
            lineas.append(
                f"Dialogue: 0,{ts(t0)},{ts(t1)},Cred,,0,0,0,,"
                f"{{\\move(540,{y0:.1f},540,{y1:.1f})\\fad(250,250)}}"
                f"{linea}")
    else:
        for a, b, txt in cues:
            linea = escapar(" ".join(txt))
            lineas.append(f"Dialogue: 0,{ts(a)},{ts(b)},Sub,,0,0,0,,{linea}")
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")


# --------------------------------------------------------------- vídeo
def construir(fecha: str, tipo: str, salida: Path,
              subtitulos: str = "creditos",
              modo_fondo: str = "completo",
              fondo: str = "", musica: str = "",
              vol_musica: float = VOL_MUSICA,
              proveedor_fondo: str = "local", consulta_fondo: str = "",
              estilo_fondo: str = "") -> int:
    carpeta = HIST / fecha
    meta_path = carpeta / "meta.json"
    if not meta_path.exists():
        log(f"[short] no existe {meta_path}")
        return 1

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    msg = next((m for m in meta.get("mensajes", []) if m.get("tipo") == tipo),
               None)
    if not msg:
        log(f"[short] no hay mensaje de tipo {tipo} para {fecha}")
        return 1

    audio_base = carpeta / f"{tipo}.mp3"
    if modo_fondo == "tarjeta":
        jpg = carpeta / f"{tipo}.jpg"
        png = carpeta / f"{tipo}.png"
        imagen = jpg if jpg.exists() else (png if png.exists() else None)
        arte = detectar_arte(imagen) if imagen else 0
    else:
        imagen = None
        if proveedor_fondo in ("pixabay", "gemini") and not fondo:
            try:
                from fondo_remoto import obtener_fondo
                prompt_g = (msg.get("frase") or "").strip()
                imagen = obtener_fondo(proveedor_fondo, tipo, fecha,
                                       consulta=consulta_fondo,
                                       estilo=estilo_fondo, prompt=prompt_g)
            except Exception as e:
                log(f"[short] fondo remoto falló ({e}); se usa local")
                imagen = None
        if imagen is None:
            try:
                imagen = elegir_fondo(fecha, tipo, fondo)
            except FileNotFoundError as e:
                log(f"[short] {e}")
                return 1
        arte = 0
    if not imagen or not audio_base.exists():
        log(f"[short] faltan archivos (imagen={'sí' if imagen else 'no'}, "
            f"audio={'sí' if audio_base.exists() else 'no'}) en {carpeta}")
        return 1

    try:
        pista = elegir_musica(fecha, musica)
    except FileNotFoundError as e:
        log(f"[short] {e}")
        return 1

    # subtítulos: voz del video o MP3 guardado + marcas
    eventos, audio = obtener_audio_palabras(carpeta, tipo, meta, audio_base)
    cues = agrupar_cues(eventos) if eventos else []
    segs = duracion_mp3(audio)
    if segs >= AVISO_SEGUNDOS:
        log(f"[short] ⚠ el audio dura {segs:.0f}s; para Shorts clásico el máximo "
            f"recomendado es {AVISO_SEGUNDOS}s")

    # cita a pantalla completa: el versículo del día a mitad del vídeo
    cita = (msg.get("frase") or "").strip()
    q0 = q1 = 0.0
    if cita and segs >= 15:
        q0 = round(segs * 0.4, 2)
        q1 = round(min(q0 + CITA_SEG, segs - 1), 2)

    titulo = f"Saludo de hoy · {meta.get('fecha_larga', fecha)}"
    pie = "Un paso diario con Jesús · WhatsApp y Telegram"
    cta = "Suscríbete · Vuelve mañana"
    salida.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        t_titulo = Path(tmp) / "titulo.txt"
        t_fecha = Path(tmp) / "fecha.txt"
        t_pie = Path(tmp) / "pie.txt"
        t_cta = Path(tmp) / "cta.txt"
        t_titulo.write_text(titulo, encoding="utf-8")
        t_fecha.write_text(meta.get("fecha_larga", fecha), encoding="utf-8")
        t_pie.write_text(pie, encoding="utf-8")
        t_cta.write_text(cta, encoding="utf-8")

        cta_ini = (max(segs - CTA_SEG, 0.0)
                   if segs and segs >= CTA_SEG + 4 else None)

        if modo_fondo == "tarjeta":
            etapas = [
                # fondo: el ARTE (sin panel de texto) escalado a cubrir
                # 1350×2400, ventana con pan lento (±60 px) y desenfoque
                f"[0:v]crop={ANCHO}:{arte}:0:0,"
                "scale=1350:2400:force_original_aspect_ratio=increase,"
                "crop=" f"{ANCHO}:{ALTO}:"
                "x='(in_w-out_w)/2+60*sin(t/10)':"
                "y='(in_h-out_h)/2+50*cos(t/13)',boxblur=24:4[bg]",
                # arte nítido centrado, con respiración (±6 px)
                f"[0:v]crop={ANCHO}:{arte}:0:0,scale={ANCHO}:-2[fg]",
            ]
            overlay = (f"[bg][fg]overlay=x=(W-w)/2:"
                       f"y='(H-h)/2-{DESPLAZA_ARTE}+6*sin(2*PI*t/6)'")
            if q1 > q0:
                overlay += f":enable='1-between(t,{q0},{q1})'"
            etapas.append(overlay + "[v]")
            origen = "[v]"
            if q1 > q0:
                etapas.append(
                    f"[v]drawbox=x=0:y=0:w=iw:h=ih:color=black@0.62:t=fill:"
                    f"enable='between(t,{q0},{q1})'[bx]")
                origen = "[bx]"
            etapas.append(
                f"{origen}drawtext=fontfile={FUENTE_BOLD}:textfile={t_titulo}:"
                "fontsize=43:fontcolor=white:borderw=3:bordercolor=black@0.55:"
                "x=(w-text_w)/2:y=120[t]")
            origen = "[t]"
            y_fecha_cta = 230
            color_cta = "white"
        else:
            # fondo completo + Ken Burns; el velo y los textos van DESPUÉS
            # del zoom → quedan fijos y legibles sobre cualquier imagen
            velo = Path(tmp) / "velo.png"
            velo_png(velo)
            t_cabecera = Path(tmp) / "cabecera.txt"
            t_cabecera.write_text("Un paso diario con Jesús", encoding="utf-8")
            etapas = [
                f"[0:v]scale={ANCHO}:{ALTO}:force_original_aspect_ratio=increase,"
                f"crop={ANCHO}:{ALTO},"
                f"zoompan=z='min(1.1,1+0.05*min(on,{GANCHO_FOTOGRAMAS})/"
                f"{GANCHO_FOTOGRAMAS}+0.05*on/(30*{segs:.2f}))':"
                "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"s={ANCHO}x{ALTO}:fps=30:d=1[base]",
                f"[base][2:v]overlay=0:0[vel]",
            ]
            if q1 > q0:
                etapas.append(
                    f"[vel]drawbox=x=0:y=0:w=iw:h=ih:color=black@0.62:"
                    f"t=fill:enable='between(t,{q0},{q1})'[bx]")
                origen = "[bx]"
            else:
                origen = "[vel]"
            etapas.append(
                f"{origen}drawtext=fontfile={FUENTE_BOLD}:"
                "textfile=" f"{t_cabecera}:fontsize=58:"
                "fontcolor=0xF7D774:borderw=3:bordercolor=black@0.6:"
                "x=(w-text_w)/2:y=110[cab]")
            # fecha bajo el título; el CTA la sustituye en los últimos 4 s
            if cta_ini is not None:
                etapas.append(
                    f"[cab]drawtext=fontfile={FUENTE}:textfile={t_fecha}:"
                    "fontsize=36:fontcolor=white:borderw=3:"
                    "bordercolor=black@0.55:x=(w-text_w)/2:y=225:"
                    f"enable='between(t,0,{cta_ini:.2f})'[f1]")
                etapas.append(
                    f"[f1]drawtext=fontfile={FUENTE_BOLD}:textfile={t_cta}:"
                    "fontsize=40:fontcolor=0xF7D774:borderw=3:"
                    "bordercolor=black@0.6:x=(w-text_w)/2:y=222:"
                    f"enable='between(t,{cta_ini:.2f},{segs + 1:.2f})'[f2]")
                origen = "[f2]"
            else:
                etapas.append(
                    f"[cab]drawtext=fontfile={FUENTE}:textfile={t_fecha}:"
                    "fontsize=36:fontcolor=white:borderw=3:"
                    "bordercolor=black@0.55:x=(w-text_w)/2:y=225[f1]")
                origen = "[f1]"
            etapas.append(
                f"{origen}drawtext=fontfile={FUENTE}:textfile={t_pie}:"
                "fontsize=36:fontcolor=white:borderw=3:"
                "bordercolor=black@0.55:x=(w-text_w)/2:y=1790[p]")
            origen = "[p]"

        if q1 > q0:
            # versículo a pantalla completa con entrada/salida en fundido
            alpha = (f"if(lt(t,{q0}),0,if(lt(t,{q0 + 0.6}),"
                     f"(t-{q0})/0.6,if(lt(t,{q1 - 0.6}),1,"
                     f"({q1}-t)/0.6)))")
            lineas_frase = envolver(f"«{cita}»")
            y0 = (ALTO - len(lineas_frase) * 76) // 2 - 30
            for i, linea in enumerate(lineas_frase):
                tf = Path(tmp) / f"frase{i}.txt"
                tf.write_text(linea, encoding="utf-8")
                etapas.append(
                    (origen if i == 0 else f"[fr{i - 1}]") +
                    f"drawtext=fontfile={FUENTE_BOLD}:textfile={tf}:"
                    "fontsize=62:fontcolor=white:borderw=4:"
                    "bordercolor=black@0.7:x=(w-text_w)/2:"
                    f"y={y0 + i * 76}:alpha='{alpha}':"
                    f"enable='between(t,{q0},{q1})'[fr{i}]")
            t_ref = Path(tmp) / "cita-ref.txt"
            t_ref.write_text(msg.get("referencia", ""), encoding="utf-8")
            etapas.append(
                f"[fr{len(lineas_frase) - 1}]drawtext="
                f"fontfile={FUENTE}:textfile={t_ref}:"
                "fontsize=44:fontcolor=white:borderw=3:"
                "bordercolor=black@0.6:x=(w-text_w)/2:"
                f"y={y0 + len(lineas_frase) * 76 + 16}:alpha='{alpha}':"
                f"enable='between(t,{q0},{q1})'[qc]")
            origen = "[qc]"

        # gancho 0–3 s (100→105 %) + Ken Burns continuo hasta 110 %
        # (en modo 'tarjeta' va al final, sobre todo el compositado)
        etapas.append(
            f"{origen}zoompan="
            f"z='min(1.1,1+0.05*min(on,{GANCHO_FOTOGRAMAS})/"
            f"{GANCHO_FOTOGRAMAS}+0.05*on/(30*{segs:.2f}))':"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"s={ANCHO}x{ALTO}:fps=30:d=1[z]")
        origen = "[z]"

        # cierre en bucle: los últimos 4 s invitan a volver (solo tarjeta,
        # en fondo completo ya reemplazó a la fecha antes del zoom)
        if modo_fondo == "tarjeta" and cta_ini is not None:
            etapas.append(
                f"{origen}drawtext=fontfile={FUENTE_BOLD}:textfile={t_cta}:"
                f"fontsize=40:fontcolor={color_cta}:borderw=3:"
                f"bordercolor=black@0.55:x=(w-text_w)/2:y={y_fecha_cta}:"
                f"enable='between(t,{cta_ini:.2f},{segs + 1:.2f})'[pc]")
            origen = "[pc]"

        if cues:
            ruta_ass = Path(tmp) / "subs.ass"
            escribir_ass(cues, ruta_ass, modo=subtitulos, duracion=segs)
            etapas.append(f"{origen}subtitles='{ruta_ass}':fontsdir='{ASSETS}'"
                          "[out]")
            log(f"[short] subtítulos {subtitulos}: {len(cues)} cuadros")
        else:
            etapas.append(f"{origen}null[out]")

        entradas = ["-loop", "1", "-framerate", "30", "-i", str(imagen)]
        idx_audio = 1
        entradas += ["-i", str(audio)]
        idx_velo = None
        idx_mus = None
        if modo_fondo != "tarjeta":
            idx_velo = 2
            entradas += ["-loop", "1", "-framerate", "30", "-i", str(velo)]
        if pista:
            idx_mus = 3 if idx_velo is not None else 2
            entradas += ["-stream_loop", "-1", "-i", str(pista)]

        filtros = ";".join(etapas)
        if pista:
            fade_out = max(segs - FADE_MUSICA_SALIDA, 0.0)
            filtro_audio = (
                f"[{idx_mus}:a]loudnorm=I=-37:TP=-9:LRA=7,"
                f"volume={vol_musica / VOL_MUSICA:.3f},"
                f"afade=t=in:st=0:d={FADE_MUSICA_ENTRADA},"
                f"afade=t=out:st={fade_out:.2f}:d={FADE_MUSICA_SALIDA}[mus];"
                "[1:a]alimiter=limit=0.95[voz];"
                "[voz][mus]amix=inputs=2:duration=first:"
                "dropout_transition=0:normalize=0,"
                "loudnorm=I=-16:TP=-1.5:LRA=11[aout]"
            )
        else:
            filtro_audio = "[1:a]loudnorm=I=-16:TP=-1.5:LRA=11[aout]"

        cmd = [
            "ffmpeg", "-y", "-v", "error",
            *entradas,
            "-filter_complex", filtros + ";" + filtro_audio,
            "-map", "[out]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", "-shortest",
            str(salida),
        ]
        r = subprocess.run(cmd)
        if r.returncode != 0:
            log("[short] ffmpeg falló")
            return r.returncode

    mb = salida.stat().st_size / 1e6
    log(f"[short] {salida} listo · {segs:.0f}s · {mb:.1f} MB · "
        f"fondo={imagen.name}" + (f" · música={pista.name}" if pista else ""))
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--fecha", default="")
    p.add_argument("--tipo", default="evangelio",
                   choices=["lectura", "salmo", "evangelio", "santo"])
    p.add_argument("--salida", default="")
    p.add_argument("--subtitulos", default="creditos",
                   choices=["fijos", "creditos"],
                   help="estilo: créditos en desplazamiento (por defecto) o anclados abajo")
    p.add_argument("--modo-fondo", default="completo",
                   choices=["completo", "tarjeta"],
                   help="completo: fondo Pixabay + velos y título (por defecto); tarjeta: diseño anterior")
    p.add_argument("--fondo", default="", help="imagen concreta (nombre en assets/fondos o ruta)")
    p.add_argument("--proveedor-fondo", default="local",
                   choices=["local", "pixabay", "gemini"],
                   help="origen del fondo: local (assets/fondos), pixabay (API) o gemini (IA). Si falla, usa local")
    p.add_argument("--consulta-fondo", default="",
                   help="consulta para Pixabay o prompt base para Gemini (en inglés funciona mejor)")
    p.add_argument("--estilo-fondo", default="",
                   help="estilo visual para Gemini (ej. 'Disney Pixar cinematic, no text')")
    p.add_argument("--musica", default="",
                   help="pista concreta (nombre en assets/musica, ruta o 'ninguna')")
    p.add_argument("--vol-musica", type=float, default=VOL_MUSICA,
                   help=f"volumen de la música (por defecto {VOL_MUSICA})")
    a = p.parse_args()

    fecha = a.fecha.strip() or datetime.now(TZ).date().isoformat()
    salida = Path(a.salida) if a.salida else BASE / "shorts" / f"{fecha}-{a.tipo}.mp4"
    return construir(fecha, a.tipo, salida, subtitulos=a.subtitulos,
                     modo_fondo=a.modo_fondo, fondo=a.fondo, musica=a.musica,
                     vol_musica=a.vol_musica,
                     proveedor_fondo=a.proveedor_fondo,
                     consulta_fondo=a.consulta_fondo,
                     estilo_fondo=a.estilo_fondo)


if __name__ == "__main__":
    sys.exit(main())
