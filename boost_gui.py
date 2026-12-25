"""
Boost Converter GUI - ESP32 DevKit V1
Install:
    py -m pip install pyserial matplotlib
Run:
    py boost_gui.py

Tutup Arduino Serial Monitor sebelum Connect.
CSV streaming 20 Hz; GUI menampilkan grafik, serial monitor, dan simpan log.
"""
import csv
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from collections import deque
from datetime import datetime
import serial
from serial.tools import list_ports
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

BAUD = 115200
CSV_FIELDS = ["pc_time", "ms", "mode", "vref_V", "vout_V", "vin_V",
              "duty_fraction", "iout_A", "ledc_count", "pwm_Hz", "fault"]

class BoostGUI:
    def __init__(self, root):
        self.root = root
        root.title("Boost Converter | PI + Anti-Windup + Fuzzy")
        root.geometry("1420x900")
        self.ser = None
        self.rx = bytearray()
        self.samples = deque(maxlen=1200)
        self.mode = "STOP"
        self.fault = "0"
        self.csv_file = None
        self.csv_writer = None
        self.last_plot = 0
        self.after_id = None

        self.build_ui()
        self.refresh_ports()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda _e: self.stop())
        self.poll_serial()

    def build_ui(self):
        outer = ttk.Frame(self.root, padding=8)
        outer.pack(fill="both", expand=True)
        left = ttk.Frame(outer, width=260)
        left.pack(side="left", fill="y", padx=(0, 8))
        right = ttk.Frame(outer)
        right.pack(side="right", fill="both", expand=True)

        # Connection
        box = ttk.LabelFrame(left, text="Koneksi ESP32", padding=8)
        box.pack(fill="x", pady=(0, 7))
        self.port_var = tk.StringVar()
        self.port_combo = ttk.Combobox(box, textvariable=self.port_var, state="readonly", width=17)
        self.port_combo.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Button(box, text="Refresh", command=self.refresh_ports).grid(row=1, column=0, sticky="ew", pady=4)
        self.connect_btn = ttk.Button(box, text="Connect", command=self.connect)
        self.connect_btn.grid(row=1, column=1, sticky="ew", pady=4)
        self.conn_label = ttk.Label(box, text="Belum terhubung")
        self.conn_label.grid(row=2, column=0, columnspan=2, sticky="w")

        # Setpoints and gains
        box = ttk.LabelFrame(left, text="Setpoint & Parameter Kontrol", padding=8)
        box.pack(fill="x", pady=7)
        self.vars = {
            "target": tk.StringVar(value="12.0"),
            "kp": tk.StringVar(value="0.004"),
            "ki": tk.StringVar(value="12"),
            "kf": tk.StringVar(value="0.02"),
        }
        rows = [("target", "Target Vout (V)"), ("kp", "Kp"), ("ki", "Ki"), ("kf", "Kf (Fuzzy)")]
        for i, (key, label) in enumerate(rows):
            ttk.Label(box, text=label).grid(row=i, column=0, sticky="w", pady=2)
            ttk.Entry(box, textvariable=self.vars[key], width=11).grid(row=i, column=1, sticky="ew", pady=2)
        ttk.Button(box, text="Kirim parameter", command=self.send_parameters).grid(
            row=4, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        # Controls
        box = ttk.LabelFrame(left, text="Mode Operasi", padding=8)
        box.pack(fill="x", pady=7)
        ttk.Button(box, text="START PI", command=lambda: self.start_mode("p")).pack(fill="x", pady=2)
        ttk.Button(box, text="START PI + FUZZY", command=lambda: self.start_mode("h")).pack(fill="x", pady=2)
        ttk.Button(box, text="START FUZZY", command=lambda: self.start_mode("f")).pack(fill="x", pady=2)
        ttk.Button(box, text="STOP (ESC)", command=self.stop).pack(fill="x", pady=2)
        ttk.Button(box, text="Reset fault", command=self.clear_fault).pack(fill="x", pady=2)
        ttk.Button(box, text="Cek status", command=lambda: self.send("d")).pack(fill="x", pady=2)

        # Live values
        box = ttk.LabelFrame(left, text="Pembacaan langsung", padding=8)
        box.pack(fill="x", pady=7)
        self.live = {}
        for i, key in enumerate(["mode", "vin", "vout", "vref", "iout", "duty", "pwm", "fault"]):
            val = tk.StringVar(value="—")
            self.live[key] = val
            ttk.Label(box, text=key.upper()).grid(row=i, column=0, sticky="w")
            ttk.Label(box, textvariable=val, font=("Consolas", 10, "bold")).grid(row=i, column=1, sticky="e")

        # Logging
        box = ttk.LabelFrame(left, text="Perekaman", padding=8)
        box.pack(fill="x", pady=7)
        self.log_btn = ttk.Button(box, text="Mulai simpan CSV", command=self.toggle_log)
        self.log_btn.pack(fill="x")
        ttk.Button(box, text="Kosongkan grafik", command=self.clear_graph).pack(fill="x", pady=4)
        ttk.Label(box, text="Data disimpan 20 sampel/detik.\nKontrol berjalan sampai STOP/fault.",
                  justify="left").pack(anchor="w")

        # Right top: status banner and chart
        self.status_var = tk.StringVar(value="Belum terhubung")
        ttk.Label(right, textvariable=self.status_var, font=("Consolas", 11, "bold")).pack(anchor="w", pady=(0, 5))

        fig = Figure(figsize=(10, 5.2), dpi=100)
        self.ax_v = fig.add_subplot(211)
        self.ax_d = fig.add_subplot(212, sharex=self.ax_v)
        self.ax_v.set_ylabel("Tegangan (V)")
        self.ax_d.set_ylabel("Duty (%)")
        self.ax_d.set_xlabel("Waktu sejak data pertama (s)")
        self.ax_v.grid(True)
        self.ax_d.grid(True)
        self.canvas = FigureCanvasTkAgg(fig, master=right)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

        # Serial monitor below graph
        mon = ttk.LabelFrame(right, text="Serial Monitor ESP32", padding=5)
        mon.pack(fill="both", expand=False, pady=(7, 0))
        toolbar = ttk.Frame(mon)
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="Bersihkan monitor", command=self.clear_monitor).pack(side="left")
        ttk.Button(toolbar, text="Kirim perintah manual", command=self.manual_command).pack(side="left", padx=6)
        self.monitor = tk.Text(mon, height=10, wrap="none", font=("Consolas", 9), state="disabled")
        self.monitor.pack(side="left", fill="both", expand=True)
        yscroll = ttk.Scrollbar(mon, orient="vertical", command=self.monitor.yview)
        yscroll.pack(side="right", fill="y")
        self.monitor.configure(yscrollcommand=yscroll.set)

    def refresh_ports(self):
        ports = [p.device for p in list_ports.comports()]
        self.port_combo["values"] = ports
        if ports and self.port_var.get() not in ports:
            self.port_var.set(ports[0])

    def connect(self):
        if self.ser and self.ser.is_open:
            try:
                self.stop()
                self.ser.close()
            except Exception:
                pass
            self.ser = None
            self.conn_label.config(text="Terputus")
            self.connect_btn.config(text="Connect")
            return
        port = self.port_var.get().strip()
        if not port:
            messagebox.showwarning("Port", "Pilih port COM ESP32 terlebih dahulu.")
            return
        try:
            self.ser = serial.Serial(port, BAUD, timeout=0.02, write_timeout=1)
            time.sleep(1.8)  # ESP32 biasanya reset saat serial dibuka
            self.rx.clear()
            self.conn_label.config(text=f"Terhubung: {port}")
            self.connect_btn.config(text="Disconnect")
            self.append_monitor(f"[GUI] Terhubung ke {port} @ {BAUD}")
            self.send("d")
        except serial.SerialException as exc:
            self.ser = None
            messagebox.showerror("Serial", str(exc))

    def send(self, command):
        if not self.ser or not self.ser.is_open:
            self.append_monitor("[GUI] Belum terhubung ke ESP32.")
            return False
        try:
            self.ser.write((command.strip() + "\n").encode("ascii"))
            self.append_monitor(f"> {command.strip()}")
            return True
        except (serial.SerialException, OSError) as exc:
            self.append_monitor(f"[ERROR TX] {exc}")
            return False

    def parse_float(self, key, low, high):
        value = float(self.vars[key].get().strip().replace(",", "."))
        if not low <= value <= high:
            raise ValueError(f"{key} harus antara {low} dan {high}.")
        return value

    def send_parameters(self):
        try:
            target = self.parse_float("target", 6.0, 12.0)
            kp = self.parse_float("kp", 0.0, 0.1)
            ki = self.parse_float("ki", 0.0, 100.0)
            kf = self.parse_float("kf", 0.0, 0.1)
        except ValueError as exc:
            messagebox.showerror("Parameter tidak valid", str(exc))
            return
        # Kirim berurutan agar parser firmware menerima setiap baris.
        commands = [f"r{target:.3f}", f"kp{kp:.6f}", f"ki{ki:.4f}", f"kf{kf:.5f}"]
        for i, cmd in enumerate(commands):
            self.root.after(i * 100, self.send, cmd)

    def start_mode(self, command):
        if not self.ser or not self.ser.is_open:
            messagebox.showwarning("Koneksi", "Hubungkan ESP32 terlebih dahulu.")
            return
        if self.mode != "STOP":
            messagebox.showwarning("Mode aktif", "Tekan STOP sebelum mengganti mode.")
            return
        try:
            self.send_parameters()
        except Exception:
            return
        # Give parameter commands time to reach firmware before START.
        self.root.after(550, self.send, command)

    def stop(self):
        self.send("s")

    def clear_fault(self):
        if messagebox.askyesno("Reset fault", "Reset hanya setelah penyebab fault diperiksa dan diatasi. Lanjutkan?"):
            self.send("c")

    def manual_command(self):
        from tkinter.simpledialog import askstring
        cmd = askstring("Perintah serial", "Masukkan perintah firmware (mis. d, r12, kp0.004, s):")
        if cmd:
            self.send(cmd)

    def append_monitor(self, line):
        self.monitor.configure(state="normal")
        self.monitor.insert("end", line + "\n")
        self.monitor.see("end")
        # Prevent the text widget from growing without bound.
        lines = int(self.monitor.index("end-1c").split(".")[0])
        if lines > 1200:
            self.monitor.delete("1.0", "200.0")
        self.monitor.configure(state="disabled")

    def clear_monitor(self):
        self.monitor.configure(state="normal")
        self.monitor.delete("1.0", "end")
        self.monitor.configure(state="disabled")

    def clear_graph(self):
        self.samples.clear()
        self.draw_graph()

    def poll_serial(self):
        if self.ser and self.ser.is_open:
            try:
                chunk = self.ser.read(4096)
                if chunk:
                    self.rx.extend(chunk)
                    while b"\n" in self.rx:
                        raw, _, rest = self.rx.partition(b"\n")
                        self.rx = bytearray(rest)
                        line = raw.decode("utf-8", errors="replace").strip()
                        if line:
                            self.handle_line(line)
            except (serial.SerialException, OSError) as exc:
                self.append_monitor(f"[SERIAL ERROR] {exc}")
                self.ser = None
                self.conn_label.config(text="Koneksi terputus")
                self.connect_btn.config(text="Connect")

        now = time.time()
        if self.samples and now - self.last_plot >= 0.25:
            self.draw_graph()
            self.last_plot = now
        self.after_id = self.root.after(20, self.poll_serial)

    def handle_line(self, line):
        self.append_monitor(line)
        if line.startswith("# STATUS"):
            fields = {}
            for token in line.split()[2:]:
                if "=" in token:
                    k, v = token.split("=", 1)
                    fields[k] = v
            self.mode = fields.get("mode", self.mode)
            self.fault = fields.get("fault", self.fault)
            self.update_status(fields)
            return
        if line.startswith("# STARTED"):
            self.mode = line.split("mode=", 1)[1].split()[0] if "mode=" in line else self.mode
            self.status_var.set(line)
            return
        if line.startswith("# STOPPED"):
            self.mode = "STOP"
            return
        if line.startswith("# FAULT_CLEARED"):
            self.fault = "0"
            return
        if line.startswith("DATA,"):
            parts = line.split(",")
            if len(parts) != 11:
                return
            try:
                ms = int(parts[1])
                mode = parts[2]
                vref, vout, vin, duty, iout = map(float, parts[3:8])
                ledc_count, pwm_hz = int(parts[8]), int(parts[9])
                fault = parts[10]
            except ValueError:
                return
            row = {
                "pc_time": datetime.now().isoformat(timespec="milliseconds"),
                "ms": ms, "mode": mode, "vref_V": vref, "vout_V": vout,
                "vin_V": vin, "duty_fraction": duty, "iout_A": iout,
                "ledc_count": ledc_count, "pwm_Hz": pwm_hz, "fault": fault,
            }
            self.samples.append(row)
            if self.csv_writer:
                self.csv_writer.writerow([row[k] for k in CSV_FIELDS])
                self.csv_file.flush()
            self.mode, self.fault = mode, fault
            self.live["mode"].set(mode)
            self.live["vin"].set(f"{vin:.3f} V")
            self.live["vout"].set(f"{vout:.3f} V")
            self.live["vref"].set(f"{vref:.3f} V")
            self.live["iout"].set(f"{iout*1000:.2f} mA")
            self.live["duty"].set(f"{duty*100:.2f} %")
            self.live["pwm"].set(f"{pwm_hz/1000:.1f} kHz")
            self.live["fault"].set(fault)
            if fault != "0":
                self.status_var.set(f"FAULT: {fault}")
            else:
                self.status_var.set(f"{mode} | Vin {vin:.2f} V | Vout {vout:.2f} V | Iout {iout*1000:.1f} mA")

    def update_status(self, f):
        self.live["mode"].set(f.get("mode", "—"))
        self.live["vin"].set(f.get("Vin", "—") + " V")
        self.live["vout"].set(f.get("Vout", "—") + " V")
        self.live["iout"].set(f.get("Iout", "—") + " A")
        self.live["duty"].set(f.get("duty", "—"))
        self.live["pwm"].set(f.get("PWM", "—"))
        self.live["fault"].set(f.get("fault", "—"))
        self.status_var.set(f"MODE {f.get('mode','?')} | FAULT {f.get('fault','?')}")

    def draw_graph(self):
        if not self.samples:
            self.ax_v.clear()
            self.ax_d.clear()
            self.ax_v.set_ylabel("Tegangan (V)")
            self.ax_d.set_ylabel("Duty (%)")
            self.ax_d.set_xlabel("Waktu (s)")
            self.ax_v.grid(True)
            self.ax_d.grid(True)
            self.canvas.draw_idle()
            return
        rows = list(self.samples)
        t0 = rows[0]["ms"]
        t = [(r["ms"] - t0) / 1000.0 for r in rows]
        self.ax_v.clear()
        self.ax_d.clear()
        self.ax_v.plot(t, [r["vout_V"] for r in rows], label="Vout")
        self.ax_v.plot(t, [r["vref_V"] for r in rows], "--", label="Vref")
        self.ax_v.plot(t, [r["vin_V"] for r in rows], ":", label="Vin")
        self.ax_v.set_ylabel("Tegangan (V)")
        self.ax_v.legend(loc="best")
        self.ax_v.grid(True)
        self.ax_d.plot(t, [r["duty_fraction"] * 100 for r in rows], label="Duty")
        self.ax_d.set_ylabel("Duty (%)")
        self.ax_d.set_xlabel("Waktu sejak data pertama (s)")
        self.ax_d.grid(True)
        self.canvas.draw_idle()

    def toggle_log(self):
        if self.csv_file:
            self.csv_file.close()
            self.csv_file = self.csv_writer = None
            self.log_btn.config(text="Mulai simpan CSV")
            self.append_monitor("[GUI] CSV ditutup.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            initialfile=f"boost_log_{datetime.now():%Y%m%d_%H%M%S}.csv",
            filetypes=[("CSV", "*.csv")])
        if not path:
            return
        self.csv_file = open(path, "w", newline="", encoding="utf-8")
        self.csv_writer = csv.writer(self.csv_file)
        self.csv_writer.writerow(CSV_FIELDS)
        self.log_btn.config(text="Stop simpan CSV")
        self.append_monitor(f"[GUI] Merekam ke {path}")

    def close(self):
        if self.ser and self.ser.is_open:
            try:
                self.ser.write(b"s\n")
                self.ser.flush()
                time.sleep(0.1)
                self.ser.close()
            except Exception:
                pass
        if self.csv_file:
            self.csv_file.close()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = BoostGUI(root)
    root.mainloop()
