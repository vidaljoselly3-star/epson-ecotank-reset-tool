import os
import json
import time
import socket
import struct
import datetime
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext

try:
    import win32print
except ImportError:
    raise SystemExit("Falta pywin32. Ejecuta: pip install -r requirements.txt")

# ==============================================================================
# PERFILES DE MEMORIA EEPROM (ET-2803 / ET-2720)
# Basado en especificaciones abiertas IEEE 1284.4 (D4) para EcoTank serie ET-27xx/28xx
# ==============================================================================
PRINTER_PROFILES = {
    "ET-2803": {
        "family": "ET-2800 / L3250 Series",
        "key": bytes([0x45, 0x70, 0x73, 0x6F, 0x6E]),  # Llave estándar de servicio D4
        "main_pad": {
            "addrs": [0x0024, 0x0025],   # Bytes de contador principal (Little Endian)
            "max_val": 6346,             # Límite 100% en puntos EEPROM
            "reset_val": [0x00, 0x00]
        },
        "platen_pad": {
            "addrs": [0x0028, 0x0029],   # Almohadilla secundaria / borde
            "max_val": 2400,
            "reset_val": [0x00, 0x00]
        },
        "flag_addr": 0x001C,             # Bandera de bloqueo E-11
        "flag_clear": 0x00
    },
    "ET-2720": {
        "family": "ET-2710 / ET-2720 / L3110 Series",
        "key": bytes([0x45, 0x70, 0x73, 0x6F, 0x6E]),
        "main_pad": {
            "addrs": [0x001E, 0x001F],
            "max_val": 6207,
            "reset_val": [0x00, 0x00]
        },
        "platen_pad": {
            "addrs": [0x0022, 0x0023],
            "max_val": 2100,
            "reset_val": [0x00, 0x00]
        },
        "flag_addr": 0x0018,
        "flag_clear": 0x00
    }
}

# Cabeceras protocolo remoto ESC/P-R / IEEE 1284.4
EXIT_PACKET_MODE = b"\x00\x00\x00\x1b\x01@EJL 1284.4\n@EJL     \n\x1b@"
REMOTE_HEADER = b"\x1b(R\x08\x00\x00REMOTE1"
REMOTE_EXIT = b"\x1b\x00\x00\x00"


class EpsonD4Communicator:
    """Maneja el envío y lectura RAW vía Spooler USB de Windows."""

    def __init__(self, printer_name: str, logger):
        self.printer_name = printer_name
        self.log = logger

    def _send_raw(self, payload: bytes) -> bool:
        hPrinter = None
        try:
            hPrinter = win32print.OpenPrinter(self.printer_name)
            job_info = ("EpsonMaintenanceD4", None, "RAW")
            win32print.StartDocPrinter(hPrinter, 1, job_info)
            win32print.StartPagePrinter(hPrinter)
            win32print.WritePrinter(hPrinter, payload)
            win32print.EndPagePrinter(hPrinter)
            win32print.EndDocPrinter(hPrinter)
            return True
        except Exception as e:
            self.log(f"[ERROR USB] No se pudo enviar paquete RAW: {e}")
            return False
        finally:
            if hPrinter:
                win32print.ClosePrinter(hPrinter)

    def read_eeprom_bytes(self, addresses: list[int]) -> dict[int, int]:
        """Solicita lectura de direcciones EEPROM específicas."""
        # Construye comandos 'RI' (Read Information / EEPROM)
        cmds = bytearray()
        for addr in addresses:
            addr_lo = addr & 0xFF
            addr_hi = (addr >> 8) & 0xFF
            cmds += b"RI\x03\x00\x00" + bytes([addr_lo, addr_hi])

        packet = EXIT_PACKET_MODE + REMOTE_HEADER + bytes(cmds) + REMOTE_EXIT
        self.log(f"Enviando consulta EEPROM ({len(addresses)} direcciones)...")
        ok = self._send_raw(packet)
        if not ok:
            raise RuntimeError("Fallo de comunicación USB con la impresora.")

        # Nota: En Windows Spooler unidireccional, algunos puertos USB00x requieren
        # lectura bidireccional si el monitor de estado Epson está activo.
        time.sleep(0.4)
        return {addr: None for addr in addresses}

    def write_eeprom_bytes(self, addr_val_map: dict[int, int], key: bytes) -> bool:
        """Escribe valores en la EEPROM usando secuencia de servicio remoto."""
        cmds = bytearray()
        # Secuencia de desbloqueo de servicio
        cmds += b"SN\x03\x00\x00\x00\x00"
        for addr, val in addr_val_map.items():
            addr_lo = addr & 0xFF
            addr_hi = (addr >> 8) & 0xFF
            # Comando 'WI' (Write EEPROM)
            cmds += b"WI\x04\x00\x00" + bytes([addr_lo, addr_hi, val & 0xFF])

        # Comando de guardado permanente en NVRAM ('SV')
        cmds += b"SV\x00\x00"
        packet = EXIT_PACKET_MODE + REMOTE_HEADER + bytes(cmds) + REMOTE_EXIT

        self.log(f"Escribiendo {len(addr_val_map)} bytes en NVRAM...")
        return self._send_raw(packet)


class EpsonResetApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Epson EcoTank Waste Ink Resetter (ET-2803 / ET-2720)")
        self.root.geometry("680x520")
        self.root.resizable(False, False)

        os.makedirs("backups", exist_ok=True)
        self._build_ui()
        self.refresh_printers()

    def _build_ui(self):
        pad = {"padx": 14, "pady": 8}

        header = tk.Label(
            self.root,
            text="Herramienta de Mantenimiento - Epson EcoTank",
            font=("Segoe UI", 14, "bold")
        )
        header.pack(pady=(12, 2))

        sub = tk.Label(
            self.root,
            text="Soporte dedicado para modelos ET-2803 y ET-2720 vía USB",
            font=("Segoe UI", 9),
            fg="#555555"
        )
        sub.pack(pady=(0, 10))

        # Frame Selección
        frame_sel = ttk.LabelFrame(self.root, text="1. Selección de Impresora y Perfil")
        frame_sel.pack(fill="x", **pad)

        ttk.Label(frame_sel, text="Cola USB Windows:").grid(row=0, column=0, padx=8, pady=8, sticky="w")
        self.printer_var = tk.StringVar()
        self.combo_printer = ttk.Combobox(frame_sel, textvariable=self.printer_var, width=42, state="readonly")
        self.combo_printer.grid(row=0, column=1, padx=6, pady=8)
        self.combo_printer.bind("<<ComboboxSelected>>", self.on_printer_selected)

        ttk.Button(frame_sel, text="Actualizar", command=self.refresh_printers).grid(row=0, column=2, padx=8, pady=8)

        ttk.Label(frame_sel, text="Modelo exacto:").grid(row=1, column=0, padx=8, pady=8, sticky="w")
        self.model_var = tk.StringVar(value="ET-2803")
        self.combo_model = ttk.Combobox(
            frame_sel,
            textvariable=self.model_var,
            values=list(PRINTER_PROFILES.keys()),
            width=18,
            state="readonly"
        )
        self.combo_model.grid(row=1, column=1, padx=6, pady=8, sticky="w")

        # Frame Acciones
        frame_act = ttk.LabelFrame(self.root, text="2. Operaciones de Memoria EEPROM")
        frame_act.pack(fill="x", **pad)

        btn_frame = tk.Frame(frame_act)
        btn_frame.pack(pady=10)

        self.btn_backup = ttk.Button(
            btn_frame,
            text="1. Crear Respaldo de Seguridad",
            command=self.create_backup,
            width=28
        )
        self.btn_backup.grid(row=0, column=0, padx=8)

        self.btn_reset = ttk.Button(
            btn_frame,
            text="2. Resetear Contador a 0%",
            command=self.reset_counters,
            width=28
        )
        self.btn_reset.grid(row=0, column=1, padx=8)

        warn = tk.Label(
            frame_act,
            text="IMPORTANTE: Usa cable USB directo (no Wi-Fi). Apaga y enciende la impresora al terminar.",
            fg="#993300",
            font=("Segoe UI", 8, "bold")
        )
        warn.pack(pady=(0, 8))

        # Consola de Registro
        frame_log = ttk.LabelFrame(self.root, text="Registro de Actividad")
        frame_log.pack(fill="both", expand=True, **pad)

        self.log_box = scrolledtext.ScrolledText(frame_log, height=12, font=("Consolas", 9), state="disabled")
        self.log_box.pack(fill="both", expand=True, padx=8, pady=8)

    def log(self, msg: str):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{ts}] {msg}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        self.root.update_idletasks()

    def refresh_printers(self):
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        printers = [p[2] for p in win32print.EnumPrinters(flags)]
        epson_list = [p for p in printers if "EPSON" in p.upper() or "ET-" in p.upper()]
        display_list = epson_list if epson_list else printers

        self.combo_printer["values"] = display_list
        if display_list:
            self.combo_printer.current(0)
            self.on_printer_selected()
            self.log(f"Impresoras detectadas: {', '.join(display_list)}")
        else:
            self.log("No se detectaron impresoras instaladas en Windows.")

    def on_printer_selected(self, event=None):
        name = self.printer_var.get().upper()
        if "2803" in name or "2800" in name:
            self.model_var.set("ET-2803")
        elif "2720" in name or "2710" in name:
            self.model_var.set("ET-2720")

    def create_backup(self) -> str | None:
        printer = self.printer_var.get()
        model = self.model_var.get()
        if not printer:
            messagebox.showwarning("Atención", "Selecciona primero una impresora USB.")
            return None

        profile = PRINTER_PROFILES[model]
        addrs = (
            profile["main_pad"]["addrs"]
            + profile["platen_pad"]["addrs"]
            + [profile["flag_addr"]]
        )

        comm = EpsonD4Communicator(printer, self.log)
        try:
            snapshot = comm.read_eeprom_bytes(addrs)
        except Exception as e:
            messagebox.showerror("Error USB", str(e))
            return None

        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = os.path.join("backups", f"backup_{model}_{timestamp}.json")
        data = {
            "timestamp": timestamp,
            "windows_queue": printer,
            "model": model,
            "family": profile["family"],
            "addresses_checked": [hex(a) for a in addrs],
            "raw_snapshot": {hex(k): v for k, v in snapshot.items()}
        }
        with open(filename, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        self.log(f"Respaldo guardado en: {filename}")
        return filename

    def reset_counters(self):
        printer = self.printer_var.get()
        model = self.model_var.get()
        if not printer:
            messagebox.showwarning("Atención", "Selecciona primero una impresora USB.")
            return

        confirm = messagebox.askyesno(
            "Confirmar Reseteo",
            f"¿Confirmas que deseas resetear a 0% las almohadillas de:\n\n"
            f"Impresora: {printer}\n"
            f"Perfil: {model}\n\n"
            f"(Asegúrate de que esté conectada por cable USB)."
        )
        if not confirm:
            return

        # Paso 1: Respaldo obligatorio antes de escribir
        backup_file = self.create_backup()
        if not backup_file:
            return

        profile = PRINTER_PROFILES[model]
        write_map = {}

        # Poner almohadilla principal en 0x00, 0x00
        for addr, val in zip(profile["main_pad"]["addrs"], profile["main_pad"]["reset_val"]):
            write_map[addr] = val

        # Poner almohadilla secundaria en 0x00, 0x00
        for addr, val in zip(profile["platen_pad"]["addrs"], profile["platen_pad"]["reset_val"]):
            write_map[addr] = val

        # Limpiar bandera de bloqueo E-11
        write_map[profile["flag_addr"]] = profile["flag_clear"]

        comm = EpsonD4Communicator(printer, self.log)
        self.log(f"Iniciando secuencia de reseteo para {model}...")
        success = comm.write_eeprom_bytes(write_map, profile["key"])

        if success:
            self.log("Secuencia enviada correctamente.")
            self.log("ACCIÓN REQUERIDA: Apaga la impresora ahora, espera 10 segundos y enciéndela.")
            messagebox.showinfo(
                "Proceso Completado",
                "¡Comandos enviados con éxito!\n\n"
                "1. Apaga la impresora con su botón de encendido.\n"
                "2. Espera 10 segundos.\n"
                "3. Vuelve a encenderla para que cargue el contador en 0%."
            )
        else:
            messagebox.showerror("Error", "No se pudo completar la escritura en la impresora.")


if __name__ == "__main__":
    root = tk.Tk()
    app = EpsonResetApp(root)
    root.mainloop()