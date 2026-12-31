#!/usr/bin/env python3
"""Lanzador GUI local para Shorts diarios (generar / generar y subir)."""
from __future__ import annotations

import subprocess
import sys
import threading
import tkinter as tk
from datetime import date
from tkinter import messagebox, scrolledtext, ttk
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
SCRIPTS = BASE / "scripts"
PY = sys.executable
CANAL = "UCNcp3QezUbh3ILEbmPfT5ug"
TIPOS = ["lectura", "salmo", "evangelio", "santo"]


def main() -> None:
    root = tk.Tk()
    root.title("Shorts Diarios — Generador local")
    root.geometry("860x680")

    frm = ttk.Frame(root, padding=12)
    frm.pack(fill="both", expand=True)
    frm.columnconfigure(1, weight=1)

    fecha_var = tk.StringVar(value=date.today().isoformat())
    prov_var = tk.StringVar(value="pixabay")
    consulta_var = tk.StringVar(value="")
    estilo_var = tk.StringVar(value="")
    subs_var = tk.StringVar(value="creditos")
    modo_var = tk.StringVar(value="completo")
    priv_var = tk.StringVar(value="private")
    tipo_vars = {t: tk.BooleanVar(value=(t == "evangelio")) for t in TIPOS}

    def row(r, label):
        ttk.Label(frm, text=label).grid(row=r, column=0, sticky="w", pady=3)

    r = 0
    row(r, "Fecha (AAAA-MM-DD):")
    ttk.Entry(frm, textvariable=fecha_var, width=16).grid(row=r, column=1, sticky="w", pady=3)
    r += 1

    row(r, "Tipos a generar:")
    box = ttk.Frame(frm)
    box.grid(row=r, column=1, sticky="w", pady=3)
    for t in TIPOS:
        ttk.Checkbutton(box, text=t, variable=tipo_vars[t]).pack(side="left", padx=6)
    r += 1

    row(r, "Origen del fondo:")
    ttk.Combobox(frm, textvariable=prov_var, values=["local", "pixabay", "gemini"],
                 width=16, state="readonly").grid(row=r, column=1, sticky="w", pady=3)
    ttk.Label(frm, text="local = assets/fondos · pixabay = fotos API · gemini = IA (requiere facturación)").grid(row=r, column=2, sticky="w")
    r += 1

    row(r, "Consulta fondo (Pixabay/Gemini):")
    ttk.Entry(frm, textvariable=consulta_var, width=60).grid(row=r, column=1, sticky="we", pady=3)
    ttk.Label(frm, text="Ej: cathedral sunlight · prayer hands").grid(row=r, column=2, sticky="w")
    r += 1

    row(r, "Estilo fondo (solo Gemini):")
    ttk.Entry(frm, textvariable=estilo_var, width=60).grid(row=r, column=1, sticky="we", pady=3)
    ttk.Label(frm, text="Ej: Disney Pixar cinematic, no text").grid(row=r, column=2, sticky="w")
    r += 1

    row(r, "Subtítulos:")
    ttk.Combobox(frm, textvariable=subs_var, values=["creditos", "fijos"], width=16, state="readonly").grid(row=r, column=1, sticky="w", pady=3)
    r += 1

    row(r, "Modo fondo:")
    ttk.Combobox(frm, textvariable=modo_var, values=["completo", "tarjeta"], width=16, state="readonly").grid(row=r, column=1, sticky="w", pady=3)
    r += 1

    row(r, "Privacidad al subir:")
    ttk.Combobox(frm, textvariable=priv_var, values=["private", "unlisted", "public"], width=16, state="readonly").grid(row=r, column=1, sticky="w", pady=3)
    ttk.Label(frm, text="Recomendado: private (revisas y publicas en Studio)").grid(row=r, column=2, sticky="w")
    r += 1

    ttk.Label(frm, text="Registro:").grid(row=r, column=0, sticky="nw", pady=3)
    log = scrolledtext.ScrolledText(frm, height=16, width=95, state="disabled")
    log.grid(row=r, column=1, columnspan=2, sticky="nsew", pady=3)
    frm.rowconfigure(r, weight=1)
    r += 1

    btns = ttk.Frame(frm)
    btns.grid(row=r, column=1, sticky="w", pady=8)
    running = {"proc": None}

    def append(text):
        log.configure(state="normal")
        log.insert("end", text)
        log.see("end")
        log.configure(state="disabled")

    def seleccionados():
        return [t for t in TIPOS if tipo_vars[t].get()]

    def comandos(subir: bool):
        fecha = fecha_var.get().strip() or date.today().isoformat()
        tipos = seleccionados()
        if not tipos:
            raise ValueError("Marca al menos un tipo.")
        cmds = []
        for tipo in tipos:
            salida = BASE / "shorts" / f"{fecha}-{tipo}.mp4"
            cmd = [PY, str(SCRIPTS / "short_youtube.py"),
                   "--fecha", fecha, "--tipo", tipo,
                   "--salida", str(salida),
                   "--subtitulos", subs_var.get(),
                   "--modo-fondo", modo_var.get(),
                   "--proveedor-fondo", prov_var.get()]
            if consulta_var.get().strip():
                cmd += ["--consulta-fondo", consulta_var.get().strip()]
            if estilo_var.get().strip():
                cmd += ["--estilo-fondo", estilo_var.get().strip()]
            cmds.append((tipo, salida, cmd))
            if subir:
                up = [PY, str(SCRIPTS / "subir_youtube.py"),
                      "--video", str(salida), "--fecha", fecha, "--tipo", tipo,
                      "--privacidad", priv_var.get(), "--canal", CANAL]
                cmds.append((tipo + " (subir)", salida, up))
        return cmds

    def ejecutar(subir: bool):
        try:
            cmds = comandos(subir)
        except Exception as e:
            messagebox.showerror("Error", str(e))
            return
        gen_btn.configure(state="disabled")
        up_btn.configure(state="disabled")

        def worker():
            ok = True
            try:
                for nombre, _salida, cmd in cmds:
                    root.after(0, append, f"\n==> {nombre}: " + " ".join(cmd) + "\n")
                    proc = subprocess.Popen(cmd, cwd=str(BASE), stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, text=True, bufsize=1)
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
                root.after(0, append, "\n✅ Terminado.\n" if ok else "\n⚠ Terminado con errores (revisa el registro).\n")
                root.after(0, lambda: gen_btn.configure(state="normal"))
                root.after(0, lambda: up_btn.configure(state="normal"))
                if ok:
                    root.after(0, lambda: messagebox.showinfo("Listo", "Shorts generados correctamente."))

        threading.Thread(target=worker, daemon=True).start()

    def abrir_shorts():
        p = BASE / "shorts"
        p.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(p)])

    gen_btn = ttk.Button(btns, text="Generar seleccionados", command=lambda: ejecutar(False))
    gen_btn.pack(side="left", padx=4)
    up_btn = ttk.Button(btns, text="Generar y subir", command=lambda: ejecutar(True))
    up_btn.pack(side="left", padx=4)
    ttk.Button(btns, text="Abrir carpeta shorts/", command=abrir_shorts).pack(side="left", padx=4)
    ttk.Button(btns, text="Cerrar", command=root.destroy).pack(side="left", padx=4)

    append("Elige fecha y tipos, luego Generar. 'Generar y subir' usa privacidad seleccionada (recomendado: private).\n")
    root.mainloop()


if __name__ == "__main__":
    main()
