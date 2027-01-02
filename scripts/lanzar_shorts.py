#!/usr/bin/env python3
"""Lanzador GUI local para Shorts diarios (generar / subir / generar y subir)."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import tkinter as tk
from datetime import date
from tkinter import messagebox, scrolledtext, ttk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from version_info import actualizar, hay_actualizacion, remoto, version_corta  # noqa: E402

BASE = Path(__file__).resolve().parent.parent
SCRIPTS = BASE / "scripts"
PY = sys.executable
CANAL = "UCNcp3QezUbh3ILEbmPfT5ug"
TIPOS = [
    ("lectura", "Reflexión sobre la primera lectura del día"),
    ("salmo", "Reflexión sobre el salmo del día"),
    ("evangelio", "Reflexión sobre el evangelio de hoy"),
    ("santo", "Reflexión sobre el santo del día"),
    ("desafio", "Desafío del día"),
]
VOZES = [
    "es-MX-JorgeNeural", "es-MX-DaliaNeural",
    "es-ES-AlvaroNeural", "es-ES-ElviraNeural", "es-ES-XimenaNeural",
    "es-US-AlonsoNeural", "es-US-PalomaNeural",
    "es-AR-TomasNeural", "es-AR-ElenaNeural",
    "es-CO-GonzaloNeural", "es-CO-SalomeNeural",
    "es-CL-CatalinaNeural", "es-CL-LorenzoNeural",
]


def main() -> None:
    root = tk.Tk()
    root.title(f"Shorts Diarios — Generador local · {version_corta()}")
    root.geometry("1240x860")

    frm = ttk.Frame(root, padding=12)
    frm.pack(fill="both", expand=True)
    frm.columnconfigure(1, weight=1)
    frm.columnconfigure(2, weight=0)

    fecha_var = tk.StringVar(value=date.today().isoformat())
    prov_var = tk.StringVar(value="pixabay")
    consulta_var = tk.StringVar(value="")
    estilo_var = tk.StringVar(value="")
    subs_var = tk.StringVar(value="creditos")
    sub_size_var = tk.StringVar(value="66")
    voz_var = tk.StringVar(value="es-MX-JorgeNeural")
    modo_var = tk.StringVar(value="completo")
    priv_var = tk.StringVar(value="private")
    fondo_var = tk.StringVar(value="(automático)")
    gen_vars = {t: tk.BooleanVar(value=(t == "evangelio")) for t, _ in TIPOS}
    up_vars = {t: tk.BooleanVar(value=False) for t, _ in TIPOS}

    def listar_fondos() -> list[str]:
        d = BASE / "assets" / "fondos"
        imgs = sorted(p.name for p in d.glob("*")
                      if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
        return ["(automático)"] + imgs

    def row(r, label):
        ttk.Label(frm, text=label).grid(row=r, column=0, sticky="w", pady=3)

    r = 0
    row(r, "Fecha (AAAA-MM-DD):")
    ttk.Entry(frm, textvariable=fecha_var, width=16).grid(
        row=r, column=1, sticky="w", pady=3)
    r += 1

    row(r, "Contenido del día:")
    box = ttk.LabelFrame(frm, text="Elige qué generar y qué subir")
    box.grid(row=r, column=1, columnspan=2, sticky="we", pady=3)
    ttk.Label(box, text="Reflexión / desafío", font="TkDefaultFont 9 bold").grid(
        row=0, column=0, sticky="w", padx=8, pady=(6, 2))
    ttk.Label(box, text="Generar", font="TkDefaultFont 9 bold").grid(
        row=0, column=1, padx=8, pady=(6, 2))
    ttk.Label(box, text="Subir", font="TkDefaultFont 9 bold").grid(
        row=0, column=2, padx=8, pady=(6, 2))
    for i, (t, etiqueta) in enumerate(TIPOS, start=1):
        ttk.Label(box, text=etiqueta).grid(
            row=i, column=0, sticky="w", padx=8, pady=2)
        ttk.Checkbutton(box, variable=gen_vars[t]).grid(
            row=i, column=1, pady=2)
        ttk.Checkbutton(box, variable=up_vars[t]).grid(
            row=i, column=2, pady=2)
    r += 1

    row(r, "Voz del Short:")
    ttk.Combobox(frm, textvariable=voz_var, values=VOZES,
                 width=30).grid(row=r, column=1, sticky="w", pady=3)
    ttk.Label(frm, text="Voces edge-tts · vacío = usar el MP3 guardado de Telegram").grid(
        row=r, column=2, sticky="w", padx=6)
    r += 1

    row(r, "Tamaño del texto (px):")
    ttk.Combobox(frm, textvariable=sub_size_var,
                 values=["48", "56", "66", "76", "86", "96"],
                 width=10, state="readonly").grid(row=r, column=1, sticky="w", pady=3)
    ttk.Label(frm, text="Predet. 66 · si una línea no cabe, se encoge sin desbordar").grid(
        row=r, column=2, sticky="w", padx=6)
    r += 1

    row(r, "Origen del fondo:")
    ttk.Combobox(frm, textvariable=prov_var, values=["local", "pixabay", "gemini"],
                 width=16, state="readonly").grid(row=r, column=1, sticky="w", pady=3)
    ttk.Label(frm, text="local = rota pix-<tipo>-* en assets/fondos · pixabay/gemini = descarga/genera").grid(
        row=r, column=2, sticky="w", padx=6)
    r += 1

    row(r, "Fondo local específico:")
    fondo_combo = ttk.Combobox(frm, textvariable=fondo_var, values=listar_fondos(), width=50)
    fondo_combo.grid(row=r, column=1, sticky="w", pady=3)

    def refrescar_fondos():
        fondo_combo["values"] = listar_fondos()
        append("[fondos] lista actualizada\n")

    ttk.Button(frm, text="Actualizar lista", command=refrescar_fondos).grid(
        row=r, column=2, sticky="w", padx=6)
    r += 1

    row(r, "Consulta fondo (Pixabay/Gemini):")
    ttk.Entry(frm, textvariable=consulta_var, width=70).grid(
        row=r, column=1, sticky="we", pady=3)
    ttk.Label(frm, text="Ej: cathedral sunlight · prayer hands").grid(
        row=r, column=2, sticky="w", padx=6)
    r += 1

    row(r, "Estilo fondo (solo Gemini):")
    ttk.Entry(frm, textvariable=estilo_var, width=70).grid(
        row=r, column=1, sticky="we", pady=3)
    ttk.Label(frm, text="Ej: Disney Pixar cinematic, no text").grid(
        row=r, column=2, sticky="w", padx=6)
    r += 1

    row(r, "Subtítulos:")
    ttk.Combobox(frm, textvariable=subs_var, values=["creditos", "fijos"], width=16,
                 state="readonly").grid(row=r, column=1, sticky="w", pady=3)
    r += 1

    row(r, "Modo fondo:")
    ttk.Combobox(frm, textvariable=modo_var, values=["completo", "tarjeta"], width=16,
                 state="readonly").grid(row=r, column=1, sticky="w", pady=3)
    r += 1

    row(r, "Privacidad al subir:")
    ttk.Combobox(frm, textvariable=priv_var, values=["private", "unlisted", "public"],
                 width=16, state="readonly").grid(row=r, column=1, sticky="w", pady=3)
    ttk.Label(frm, text="private = solo tú · unlisted = con enlace · public = en el canal").grid(
        row=r, column=2, sticky="w", padx=6)
    r += 1

    ttk.Label(frm, text="Registro:").grid(row=r, column=0, sticky="nw", pady=3)
    log = scrolledtext.ScrolledText(frm, height=13, width=120, state="disabled")
    log.grid(row=r, column=1, columnspan=2, sticky="nsew", pady=3)
    frm.rowconfigure(r, weight=1)
    r += 1

    btns = ttk.Frame(frm)
    btns.grid(row=r, column=1, columnspan=2, sticky="w", pady=8)
    running = {"proc": None}

    def append(text):
        log.configure(state="normal")
        log.insert("end", text)
        log.see("end")
        log.configure(state="disabled")

    def salida_para(fecha: str, tipo: str) -> Path:
        return BASE / "shorts" / f"{fecha}-{tipo}.mp4"

    def cmd_generar(fecha: str, tipo: str, salida: Path):
        cmd = [PY, str(SCRIPTS / "short_youtube.py"),
               "--fecha", fecha, "--tipo", tipo,
               "--salida", str(salida),
               "--subtitulos", subs_var.get(),
               "--subtitulo-tamano", sub_size_var.get(),
               "--voz", voz_var.get().strip(),
               "--modo-fondo", modo_var.get(),
               "--proveedor-fondo", prov_var.get()]
        fondo_sel = fondo_var.get().strip()
        if fondo_sel and fondo_sel != "(automático)":
            cmd += ["--fondo", fondo_sel]
        if consulta_var.get().strip():
            cmd += ["--consulta-fondo", consulta_var.get().strip()]
        if estilo_var.get().strip():
            cmd += ["--estilo-fondo", estilo_var.get().strip()]
        return cmd

    def cmd_subir(fecha: str, tipo: str, salida: Path):
        return [PY, str(SCRIPTS / "subir_youtube.py"),
                "--video", str(salida), "--fecha", fecha, "--tipo", tipo,
                "--privacidad", priv_var.get(), "--canal", CANAL]

    def env_con_secretos(extra: dict | None = None) -> dict:
        """Entorno para subprocesos: agrega GEMINI_API_KEY desde secrets/ si falta."""
        env = dict(os.environ)
        if not env.get("GEMINI_API_KEY"):
            p = Path.home() / ".config" / "opencode" / "secrets" / "gemini.key"
            if p.exists():
                env["GEMINI_API_KEY"] = p.read_text(encoding="utf-8").strip()
        if extra:
            env.update(extra)
        return env

    def asegurar_textos(fecha: str, tipos_gen: list[str]) -> list[tuple]:
        """Si faltan los textos del día, ofrece git pull o generación local.

        Devuelve comandos extra a anteponer (generar.py + generar_audio.py)
        o [] si ya existen / se descargaron. Lanza ValueError si se cancela.
        """
        if not tipos_gen or all(t == "desafio" for t in tipos_gen):
            return []
        meta_path = BASE / "docs" / "historial" / fecha / "meta.json"
        if meta_path.exists():
            return []

        def orden_local() -> list[tuple]:
            return [
                ("textos del día", meta_path,
                 [PY, str(SCRIPTS / "generar.py"), "--fecha", fecha,
                  "--regenerar", "false"], None),
                ("audios del día", meta_path,
                 [PY, str(SCRIPTS / "generar_audio.py")],
                 env_con_secretos({"FECHA": fecha})),
            ]

        msg = (f"No existen los textos del {fecha} en esta copia local "
               f"(docs/historial/{fecha}/meta.json).\n\n"
               "Los textos los genera GitHub Actions a las 06:30 (hora MX) y "
               "llegan con «git pull».\n\n"
               "• SÍ = descargarlos ahora desde GitHub (git pull).\n"
               "• NO = generarlos localmente ahora (usa Gemini; puede tardar "
               "algunos minutos).\n"
               "• Cancelar = no hacer nada.")
        resp = messagebox.askyesnocancel("Faltan los textos del día", msg)
        if resp is None:
            raise ValueError("Generación cancelada: faltan los textos del día.")
        if resp:  # Sí → git pull
            root.config(cursor="watch")
            root.update_idletasks()
            try:
                ok, detalle = actualizar()
            finally:
                root.config(cursor="")
            if ok and meta_path.exists():
                append(f"[textos] descargados con git pull ({fecha})\n")
                return []
            if ok:
                append("[textos] git pull OK, pero aún no están los textos "
                       "(¿todavía no corrió la generación de las 06:30?).\n")
            else:
                append(f"[textos] git pull falló:\n{detalle}\n")
            if messagebox.askyesno(
                    "Faltan los textos del día",
                    "Aún no están disponibles. ¿Generarlos localmente ahora?"):
                return orden_local()
            raise ValueError(
                "No se pudieron obtener los textos del día. Inténtalo de nuevo "
                "después de las 06:30 (MX) o con «Actualizar» en esta ventana.")
        # No → generar localmente
        return orden_local()

    def preparar(accion: str) -> list[tuple[str, Path, list[str], dict | None]]:
        """Prepara la lista de comandos; lanza ValueError si falta algo."""
        fecha = fecha_var.get().strip() or date.today().isoformat()
        gen = [t for t, _ in TIPOS if gen_vars[t].get()]
        up = [t for t, _ in TIPOS if up_vars[t].get()]
        if accion == "generar" and not gen:
            raise ValueError("Marca al menos un tipo en la columna «Generar».")
        if accion == "subir" and not up:
            raise ValueError("Marca al menos un tipo en la columna «Subir».")
        if accion == "ambos" and not gen:
            raise ValueError("Marca al menos un tipo en la columna «Generar».")

        subir_tipos = up if accion == "subir" else (gen if accion == "ambos" else [])
        cmds: list[tuple[str, Path, list[str], dict | None]] = []
        if accion in ("generar", "ambos"):
            cmds.extend(asegurar_textos(fecha, gen))
            for tipo in gen:
                salida = salida_para(fecha, tipo)
                cmds.append((tipo, salida, cmd_generar(fecha, tipo, salida), None))
        for tipo in subir_tipos:
            salida = salida_para(fecha, tipo)
            if not salida.exists() and accion == "subir":
                raise ValueError(
                    f"No existe {salida.name}. Genera primero los Shorts "
                    "antes de subirlos.")
            cmds.append((f"{tipo} (subir)", salida, cmd_subir(fecha, tipo, salida), None))
        return cmds

    def ejecutar(accion: str):
        try:
            cmds = preparar(accion)
        except Exception as e:
            messagebox.showerror("Error", str(e))
            return

        # Confirmación explícita antes de tocar YouTube
        subidos = [salida for nombre, salida, _cmd, _env in cmds
                   if nombre.endswith(" (subir)")]
        if subidos:
            lista = "\n".join(f"• {p.name}" for p in subidos)
            if not messagebox.askyesno(
                    "Confirmar subida",
                    f"Se subirán {len(subidos)} Short(s) con privacidad "
                    f"'{priv_var.get()}' al canal «Un paso diario con Jesús»:\n\n"
                    f"{lista}\n\n¿Continuar?"):
                return

        for b in (gen_btn, up_btn, subir_btn):
            b.configure(state="disabled")

        def worker():
            ok = True
            try:
                for nombre, _salida, cmd, env in cmds:
                    root.after(0, append, f"\n==> {nombre}: " + " ".join(cmd) + "\n")
                    proc = subprocess.Popen(cmd, cwd=str(BASE), stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, text=True, bufsize=1,
                                            env=env if env is not None else env_con_secretos())
                    running["proc"] = proc
                    assert proc.stdout is not None
                    for line in proc.stdout:
                        root.after(0, append, line)
                    rc = proc.wait()
                    running["proc"] = None
                    if rc != 0:
                        ok = False
                        root.after(0, append, f"❌ {nombre} falló (código {rc})\n")
            except Exception as e:
                ok = False
                root.after(0, append, f"\n❌ Error: {e}\n")
            finally:
                root.after(0, append,
                           "\n✅ Terminado.\n" if ok else
                           "\n⚠ Terminado con errores (revisa el registro).\n")
                for b in (gen_btn, up_btn, subir_btn):
                    root.after(0, lambda b=b: b.configure(state="normal"))
                if ok:
                    fin = ("Shorts generados correctamente." if accion == "generar" else
                           "Shorts subidos correctamente (revisa el enlace en el registro)."
                           if accion == "subir" else
                           "Shorts generados y subidos correctamente.")
                    root.after(0, lambda: messagebox.showinfo("Listo", fin))

        threading.Thread(target=worker, daemon=True).start()

    def abrir_shorts():
        p = BASE / "shorts"
        p.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(p)])

    def abrir_fondos():
        p = BASE / "assets" / "fondos"
        p.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(p)])

    auto_check_var = tk.BooleanVar(value=True)

    def buscar_actualizacion(manual: bool = True):
        def _check():
            disp, detalle = hay_actualizacion()
            root.after(0, append,
                       f"[versión {version_corta()}] {detalle}\n"
                       + ("Pulsa «Actualizar ahora» para instalarla.\n" if disp else ""))
            if manual and disp:
                root.after(0, lambda: messagebox.showinfo(
                    "Actualización disponible", detalle))
        threading.Thread(target=_check, daemon=True).start()

    def actualizar_ahora():
        if not messagebox.askyesno(
                "Actualizar aplicación",
                f"Se ejecutará «git pull --ff-only» en:\n{BASE}\n\n"
                "Si hay cambios locales en conflicto, la actualización se "
                "detendrá sin tocar tus archivos. ¿Continuar?"):
            return
        root.config(cursor="watch")

        def _do():
            ok, detalle = actualizar()
            root.after(0, lambda: root.config(cursor=""))
            root.after(0, append, f"[actualización] {'OK' if ok else 'falló'}:\n{detalle}\n")
            if ok:
                root.after(0, lambda: messagebox.showinfo(
                    "Actualización lista",
                    "La aplicación quedó actualizada. Cierra y vuelve a abrir "
                    "esta ventana para cargar la nueva versión."))
            else:
                root.after(0, lambda: messagebox.showerror(
                    "No se pudo actualizar", detalle))
        threading.Thread(target=_do, daemon=True).start()

    def mostrar_acerca():
        win = tk.Toplevel(root)
        win.title(f"Acerca de · Shorts Diarios {version_corta()}")
        win.geometry("520x280")
        info = (
            f"Shorts Diarios — Generador local\n"
            f"Versión: {version_corta()}\n\n"
            f"Carpeta: {BASE}\n"
            f"Remoto: {remoto()}\n\n"
            "Actualización manual: «Actualizar ahora» (git pull --ff-only).\n"
            "Al abrir, la app solo consulta si hay versión nueva (git fetch);\n"
            "nunca se actualiza sola para no pisar trabajo local.\n\n"
            "Cambios por versión: CHANGELOG.md (en la carpeta del proyecto).")
        ttk.Label(win, text=info, justify="left", anchor="nw").pack(
            fill="both", expand=True, padx=12, pady=12)
        fila = ttk.Frame(win)
        fila.pack(pady=8)
        ttk.Button(fila, text="Buscar actualización",
                   command=lambda: buscar_actualizacion(True)).pack(side="left", padx=4)
        ttk.Button(fila, text="Actualizar ahora",
                   command=actualizar_ahora).pack(side="left", padx=4)
        ttk.Button(fila, text="Cerrar", command=win.destroy).pack(side="left", padx=4)

    fila1 = ttk.Frame(btns)
    fila1.pack(anchor="w")
    gen_btn = ttk.Button(fila1, text="Generar seleccionados",
                         command=lambda: ejecutar("generar"))
    gen_btn.pack(side="left", padx=4)
    subir_btn = ttk.Button(fila1, text="Subir generados (sin regenerar)",
                           command=lambda: ejecutar("subir"))
    subir_btn.pack(side="left", padx=4)
    up_btn = ttk.Button(fila1, text="Generar y subir",
                        command=lambda: ejecutar("ambos"))
    up_btn.pack(side="left", padx=4)

    fila2 = ttk.Frame(btns)
    fila2.pack(anchor="w", pady=(6, 0))
    ttk.Button(fila2, text="Abrir carpeta de videos (shorts/)",
               command=abrir_shorts).pack(side="left", padx=4)
    ttk.Button(fila2, text="Abrir carpeta fondos (assets/fondos/)",
               command=abrir_fondos).pack(side="left", padx=4)
    ttk.Button(fila2, text="Buscar actualización",
               command=lambda: buscar_actualizacion(True)).pack(side="left", padx=4)
    ttk.Button(fila2, text="Actualizar ahora",
               command=actualizar_ahora).pack(side="left", padx=4)
    ttk.Button(fila2, text="Acerca de", command=mostrar_acerca).pack(side="left", padx=4)
    ttk.Checkbutton(fila2, text="Buscar actualizaciones al abrir",
                    variable=auto_check_var).pack(side="left", padx=8)
    ttk.Button(fila2, text="Cerrar", command=root.destroy).pack(side="left", padx=4)

    append(
        f"Shorts Diarios · {version_corta()}\n"
        "Flujo recomendado: marca «Generar» → Genera → revisa los MP4 en shorts/ "
        "→ marca «Subir» solo en los que quieras → Subir generados.\n"
        "Fondo: 'automático' rota pix-<tipo>-* en assets/fondos (puedes agregar "
        "más con ese prefijo, p. ej. pix-salmo-4.jpg). Si eliges un archivo "
        "específico, ese manda. Pixabay/Gemini cachean por fecha+tipo; para "
        "forzar otra descarga de Pixabay borra desc-pixabay-<tipo>-<fecha>.jpg.\n"
        "Textos del día: si falta meta.json, el programa ofrece descargarlos "
        "(git pull) o generarlos localmente.\n"
        "La subida usa la CLI con OAuth ya configurada al canal "
        "«Un paso diario con Jesús» y evita duplicados mediante registro en "
        "docs/historial/<fecha>/. 'unlisted' = no aparece en el canal ni en "
        "búsquedas, pero cualquiera con el enlace puede verlo.\n")

    def _auto_check_al_abrir():
        if auto_check_var.get():
            disp, detalle = hay_actualizacion()
            root.after(0, append, f"[versión {version_corta()}] {detalle}\n")

    threading.Thread(target=_auto_check_al_abrir, daemon=True).start()
    root.mainloop()


if __name__ == "__main__":
    main()
