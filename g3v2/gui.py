"""Ventana simple para configurar el mando desde la PC (Windows, Linux o Mac).

    python -m g3v2.gui        (en Windows: doble clic en iniciar.bat)

Necesita Bluetooth en la PC (un adaptador USB Bluetooth 4.0 o más nuevo) y
la librería bleak. Toda escritura guarda antes un respaldo y después vuelve a
leer el mando para confirmar. La luz está verificada en un G3 V2 real; las
demás pestañas dicen "sin probar" porque todavía no se probaron en un mando real.
Nunca se toca el firmware.
"""

from __future__ import annotations

import asyncio
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk

from . import settings as S
from .commands import BACKUP_DIR, Pad

TITLE = "Configurador Machenike G3 V2"


class Worker:
    """Bucle asyncio en un hilo aparte para que la ventana no se congele.

    Los resultados vuelven a la ventana por una cola que se revisa desde el hilo
    de la ventana (tkinter no admite llamadas desde otros hilos).
    """

    def __init__(self, root: tk.Tk):
        self.root = root
        self.results: queue.Queue = queue.Queue()
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self._poll()

    def _poll(self):
        try:
            while True:
                fn, arg = self.results.get_nowait()
                fn(arg)
        except queue.Empty:
            pass
        self.root.after(50, self._poll)

    def run(self, coro, done=None, fail=None):
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)

        def finished(f):
            exc = f.exception()
            if exc is not None:
                self.results.put((fail or self._error, exc))
            elif done:
                self.results.put((done, f.result()))
        fut.add_done_callback(finished)

    def _error(self, exc):
        messagebox.showerror(TITLE, str(exc) or exc.__class__.__name__)


class App:
    def __init__(self, root: tk.Tk, pad_factory=Pad.ble):
        self.root = root
        self.pad_factory = pad_factory
        self.worker = Worker(root)
        self.pad: Pad | None = None
        self.devices: list[dict] = []
        self.state: dict = {}
        root.title(TITLE)
        root.minsize(620, 460)
        self._build_top()
        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill="both", expand=True, padx=8, pady=4)
        self.status = tk.StringVar(value="Conectá un adaptador Bluetooth, despertá el mando y tocá «Buscar».")
        ttk.Label(root, textvariable=self.status, anchor="w", relief="sunken").pack(fill="x", side="bottom")
        self._placeholder()

    # ------------- barra superior -------------
    def _build_top(self):
        f = ttk.Frame(self.root)
        f.pack(fill="x", padx=8, pady=6)
        self.btn_scan = ttk.Button(f, text="Buscar mandos", command=self.scan)
        self.btn_scan.pack(side="left")
        self.cmb = ttk.Combobox(f, state="readonly", width=40)
        self.cmb.pack(side="left", padx=6)
        self.btn_conn = ttk.Button(f, text="Conectar", command=self.connect)
        self.btn_conn.pack(side="left")
        self.btn_disc = ttk.Button(f, text="Desconectar", command=self.disconnect, state="disabled")
        self.btn_disc.pack(side="left", padx=6)

    def _placeholder(self):
        f = ttk.Frame(self.tabs, padding=16)
        ttk.Label(f, wraplength=560, justify="left", text=(
            "1. Cerrá Keylinker en el teléfono (si está abierta se queda con el mando).\n"
            "2. Prendé el mando en modo Bluetooth.\n"
            "3. Tocá «Buscar mandos», elegilo y tocá «Conectar».\n\n"
            "Antes del primer cambio se guarda un respaldo de todos los ajustes en\n"
            f"{BACKUP_DIR}\n\nEsta app nunca actualiza ni toca el firmware.")).pack(anchor="w")
        self.tabs.add(f, text="Inicio")

    def busy(self, text):
        self.status.set(text)
        self.root.config(cursor="watch")

    def idle(self, text=""):
        self.status.set(text)
        self.root.config(cursor="")

    def fail(self, exc):
        self.idle("Algo falló. No se cambió nada más.")
        messagebox.showerror(TITLE, str(exc) or exc.__class__.__name__)

    # ------------- conexión -------------
    def scan(self):
        from .discovery import scan
        self.busy("Buscando mandos…")

        def done(devs):
            self.devices = devs
            self.cmb["values"] = [f"{d['name'] or 'sin nombre'}  ({d['address']})" for d in devs]
            if devs:
                self.cmb.current(0)
            self.idle(f"Encontré {len(devs)} mando(s)." if devs else
                      "No encontré mandos. ¿Está prendido y con Keylinker cerrada?")
        self.worker.run(scan(8.0, False), done, self.fail)

    def connect(self):
        if not self.devices or self.cmb.current() < 0:
            messagebox.showinfo(TITLE, "Primero buscá y elegí un mando.")
            return
        address = self.devices[self.cmb.current()]["address"]
        self.busy("Conectando y leyendo los ajustes…")

        async def go():
            pad = self.pad_factory(address)
            await pad.__aenter__()
            return pad, await pad.read_all(), await self._turbo_lists(pad)
        self.worker.run(go(), self._connected, self.fail)

    @staticmethod
    async def _turbo_lists(pad):
        return await pad.turbo_lists() if pad.has("turbo") else ([], [])

    def _connected(self, result):
        self.pad, self.state, self.turbo_lists = result
        self.btn_disc.config(state="normal")
        self.btn_conn.config(state="disabled")
        self._build_tabs()
        self.idle("Conectado. La luz está verificada; lo demás todavía no se probó en un mando real.")

    def disconnect(self):
        if self.pad:
            pad, self.pad = self.pad, None
            self.worker.run(pad.__aexit__(None, None, None))
        self.btn_disc.config(state="disabled")
        self.btn_conn.config(state="normal")
        for t in self.tabs.tabs():
            self.tabs.forget(t)
        self._placeholder()
        self.idle("Desconectado.")

    # ------------- aplicar -------------
    def apply(self, kind, obj):
        self.busy("Guardando respaldo y enviando el cambio…")

        async def go():
            ok = await self.pad.apply(kind, obj)
            return ok, await self.pad.read(kind)

        def done(res):
            ok, new = res
            self.state[kind] = new
            path = self.pad.backup_path
            if ok:
                self.idle(f"Listo, el mando confirmó el cambio. Respaldo: {path}")
            else:
                self.idle("El mando no muestra el cambio al volver a leer.")
                messagebox.showwarning(TITLE, "Al volver a leer, el mando no muestra el cambio.\n"
                                       f"Podés restaurar el respaldo desde la pestaña Respaldo:\n{path}")
        self.worker.run(go(), done, self.fail)

    # ------------- pestañas -------------
    def _build_tabs(self):
        for t in self.tabs.tabs():
            self.tabs.forget(t)
        builders = [("iluminacion", "Luz (verificado)", self._tab_light),
                    ("vibracion", "Vibración (sin probar)", self._tab_motor),
                    ("palancas", "Palancas (sin probar)", lambda f: self._tab_axes(f, "palancas")),
                    ("gatillos", "Gatillos (sin probar)", lambda f: self._tab_axes(f, "gatillos")),
                    ("turbo", "Turbo (sin probar)", self._tab_turbo),
                    ("botones", "Botones (sin probar)", self._tab_remap)]
        for kind, title, build in builders:
            if kind in self.state:
                f = ttk.Frame(self.tabs, padding=12)
                build(f)
                self.tabs.add(f, text=title)
        f = ttk.Frame(self.tabs, padding=12)
        self._tab_backup(f)
        self.tabs.add(f, text="Respaldo")

    def _tab_light(self, f):
        luz: S.Lighting = self.state["iluminacion"]
        z = luz.zonas[0]
        color = tk.StringVar(value=z.color)
        brillo = tk.IntVar(value=z.brillo)
        resp = tk.BooleanVar(value=z.respiracion)
        sw = tk.Label(f, width=8, bg=z.color, relief="groove")
        sw.grid(row=0, column=1, sticky="w", pady=4)

        def pick():
            c = colorchooser.askcolor(color.get(), title="Color de la luz")[1]
            if c:
                color.set(c.upper())
                sw.config(bg=c)
        ttk.Label(f, text="Color").grid(row=0, column=0, sticky="w")
        ttk.Button(f, text="Elegir color…", command=pick).grid(row=0, column=2, padx=6)
        ttk.Label(f, text="Brillo").grid(row=1, column=0, sticky="w")
        ttk.Scale(f, from_=0, to=255, variable=brillo, length=260).grid(row=1, column=1, columnspan=2, sticky="w")
        ttk.Checkbutton(f, text="Respiración (la luz sube y baja)", variable=resp).grid(
            row=2, column=0, columnspan=3, sticky="w", pady=4)
        if len(luz.zonas) > 1:
            ttk.Label(f, text=f"El mando tiene {len(luz.zonas)} zonas; aquí se cambia la primera.").grid(
                row=3, column=0, columnspan=3, sticky="w")

        def go():
            nueva = S.Lighting([S.Zone(*zz.as_bytes()) for zz in luz.zonas])
            n = nueva.zonas[0]
            n.r, n.g, n.b = S.parse_color(color.get())
            n.brillo = int(brillo.get())
            n.d5 = (n.d5 | 0x80) if resp.get() else (n.d5 & 0x7F)
            self.apply("iluminacion", nueva)
        ttk.Button(f, text="Aplicar al mando", command=go).grid(row=4, column=0, pady=12, sticky="w")

    def _tab_motor(self, f):
        m: S.Motors = self.state["vibracion"]
        izq = tk.IntVar(value=m.porcentajes[0])
        der = tk.IntVar(value=m.porcentajes[1])
        for row, (txt, var) in enumerate((("Motor izquierdo %", izq), ("Motor derecho %", der))):
            ttk.Label(f, text=txt).grid(row=row, column=0, sticky="w")
            ttk.Scale(f, from_=0, to=100, variable=var, length=260).grid(row=row, column=1)
            ttk.Label(f, textvariable=var, width=4).grid(row=row, column=2)
        ttk.Button(f, text="Aplicar al mando", command=lambda: self.apply(
            "vibracion", m.with_pct(int(izq.get()), int(der.get())))).grid(row=3, column=0, pady=12, sticky="w")

    def _tab_axes(self, f, kind):
        ax: S.Axes = self.state[kind]
        palancas = kind == "palancas"
        vars_ = {}
        for col, (lado, side) in enumerate((("izquierda", ax.izquierda), ("derecha", ax.derecha))):
            box = ttk.LabelFrame(f, text=f"{'Palanca' if palancas else 'Gatillo'} {lado}", padding=8)
            box.grid(row=0, column=col, padx=6, sticky="n")
            v = {"zm": tk.IntVar(value=side.zona_muerta), "max": tk.IntVar(value=side.rango_max),
                 "ix": tk.BooleanVar(value=bool(side.flags & 1)), "iy": tk.BooleanVar(value=bool(side.flags & 2))}
            ttk.Label(box, text="Zona muerta").grid(row=0, column=0, sticky="w")
            ttk.Spinbox(box, from_=0, to=ax.escala - 1, textvariable=v["zm"], width=6).grid(row=0, column=1)
            ttk.Label(box, text="Rango máximo").grid(row=1, column=0, sticky="w")
            ttk.Spinbox(box, from_=1, to=ax.escala, textvariable=v["max"], width=6).grid(row=1, column=1)
            if palancas:
                ttk.Checkbutton(box, text="Invertir X", variable=v["ix"]).grid(row=2, column=0, sticky="w")
                ttk.Checkbutton(box, text="Invertir Y", variable=v["iy"]).grid(row=3, column=0, sticky="w")
            vars_[lado] = v
        swap = tk.BooleanVar(value=ax.intercambiar)
        ttk.Checkbutton(f, text=f"Intercambiar {'palancas' if palancas else 'gatillos'} izquierda/derecha",
                        variable=swap).grid(row=1, column=0, columnspan=2, sticky="w", pady=6)
        ttk.Label(f, text=f"Escala 0 a {ax.escala}. La curva se deja como está.").grid(
            row=2, column=0, columnspan=2, sticky="w")

        def go():
            nuevo = S.Axes.parse(ax.raw, ax.escala)
            for lado, side in (("izquierda", nuevo.izquierda), ("derecha", nuevo.derecha)):
                v = vars_[lado]
                side.zona_muerta, side.rango_max = int(v["zm"].get()), int(v["max"].get())
                flags = side.flags & ~7
                if palancas:
                    flags |= (1 if v["ix"].get() else 0) | (2 if v["iy"].get() else 0)
                else:
                    flags |= side.flags & 3
                side.flags = flags | (4 if swap.get() else 0)
            try:
                nuevo.encode()
            except S.ProtocolError as e:
                messagebox.showerror(TITLE, str(e))
                return
            self.apply(kind, nuevo)
        ttk.Button(f, text="Aplicar al mando", command=go).grid(row=3, column=0, pady=12, sticky="w")

    def _tab_turbo(self, f):
        t: S.Turbo = self.state["turbo"]
        lista, lista_auto = self.turbo_lists
        if not lista:
            ttk.Label(f, text="El mando no informó botones con turbo.").pack(anchor="w")
            return
        modos = {}
        grid = ttk.Frame(f)
        grid.pack(anchor="w")
        for i, code in enumerate(lista):
            r, c = divmod(i, 3)
            box = ttk.Frame(grid, padding=2)
            box.grid(row=r, column=c, sticky="w", padx=6)
            actual = "auto" if t.auto >> i & 1 else "manual" if t.manual >> i & 1 else "no"
            var = tk.StringVar(value=actual)
            ttk.Label(box, text=S.key_name(code), width=8).pack(side="left")
            opts = ["no", "manual"] + (["auto"] if code in lista_auto else [])
            ttk.Combobox(box, values=opts, textvariable=var, state="readonly", width=7).pack(side="left")
            modos[code] = var
        vel = tk.IntVar(value=t.raw[1])
        fv = ttk.Frame(f)
        fv.pack(anchor="w", pady=8)
        ttk.Label(fv, text="Intervalo (en pasos de 10 ms)").pack(side="left")
        ttk.Spinbox(fv, from_=1, to=255, textvariable=vel, width=6).pack(side="left", padx=6)

        def go():
            m = a = 0
            for i, code in enumerate(lista):
                if modos[code].get() == "manual":
                    m |= 1 << i
                elif modos[code].get() == "auto":
                    a |= 1 << i
            self.apply("turbo", t.with_bits(m, a, int(vel.get())))
        ttk.Button(f, text="Aplicar al mando", command=go).pack(anchor="w", pady=8)

    def _tab_remap(self, f):
        rm: S.Remap = self.state["botones"]
        nombres = [S.key_name(c) for c in rm.origen]
        vars_ = []
        grid = ttk.Frame(f)
        grid.pack(anchor="w")
        for i, (o, a) in enumerate(zip(rm.origen, rm.actual)):
            r, c = divmod(i, 2)
            ttk.Label(grid, text=f"{S.key_name(o)} →", width=10).grid(row=r, column=c * 2, sticky="e", pady=2)
            v = tk.StringVar(value=S.key_name(a))
            ttk.Combobox(grid, values=nombres, textvariable=v, state="readonly", width=12).grid(
                row=r, column=c * 2 + 1, sticky="w", padx=4)
            vars_.append(v)

        def go(reset=False):
            nuevo = S.Remap(list(rm.origen), list(rm.origen))
            if not reset:
                nuevo.actual = [rm.origen[nombres.index(v.get())] for v in vars_]
            self.apply("botones", nuevo)
        b = ttk.Frame(f)
        b.pack(anchor="w", pady=10)
        ttk.Button(b, text="Aplicar al mando", command=go).pack(side="left")
        ttk.Button(b, text="Quitar todas las reasignaciones", command=lambda: go(True)).pack(side="left", padx=8)

    def _tab_backup(self, f):
        ttk.Label(f, wraplength=560, justify="left", text=(
            "Antes del primer cambio de cada conexión la app guarda sola un respaldo.\n"
            "También podés guardar uno cuando quieras y volver a cargarlo después.\n"
            "Las macros M1/M2 no se tocan: seguí usando Keylinker para eso.")).pack(anchor="w")
        b = ttk.Frame(f)
        b.pack(anchor="w", pady=10)
        ttk.Button(b, text="Guardar respaldo…", command=self.save_backup).pack(side="left")
        ttk.Button(b, text="Restaurar respaldo…", command=self.restore_backup).pack(side="left", padx=6)
        ttk.Button(b, text="Abrir carpeta de respaldos", command=self.open_folder).pack(side="left")

    def save_backup(self):
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        path = filedialog.asksaveasfilename(initialdir=BACKUP_DIR, defaultextension=".json",
                                            filetypes=[("Respaldo", "*.json")])
        if not path:
            return
        self.busy("Leyendo el mando y guardando…")
        self.worker.run(self.pad.backup(path), lambda p: self.idle(f"Respaldo guardado: {p}"), self.fail)

    def restore_backup(self):
        path = filedialog.askopenfilename(initialdir=BACKUP_DIR, filetypes=[("Respaldo", "*.json")])
        if not path or not messagebox.askyesno(TITLE, "¿Escribir en el mando los ajustes de ese respaldo?\n"
                                               "Antes se guarda un respaldo de cómo está ahora."):
            return
        self.busy("Restaurando…")

        async def go():
            res = await self.pad.restore(path)
            return res, await self.pad.read_all()

        def done(r):
            res, self.state = r
            self._build_tabs()
            malos = [k for k, ok in res.items() if not ok]
            self.idle("Restaurado." if not malos else f"Revisar: {', '.join(malos)}")
        self.worker.run(go(), done, self.fail)

    @staticmethod
    def open_folder():
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(BACKUP_DIR)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.run(["open", str(BACKUP_DIR)], check=False)
        else:
            subprocess.run(["xdg-open", str(BACKUP_DIR)], check=False)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
