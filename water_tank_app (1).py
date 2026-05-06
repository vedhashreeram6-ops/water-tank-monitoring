import customtkinter as ctk
import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.patches import FancyBboxPatch
import random, time, threading, requests, csv, os
from datetime import datetime
from collections import deque
from tkinter import messagebox

# ── Theme ──────────────────────────────────────────────────
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")
BG      = "#080d17"; SURFACE = "#0e1726"; CARD = "#121e30"
BORDER  = "#1e3050"; ACCENT  = "#0ea5e9"; ACCENT2 = "#38bdf8"
SUCCESS = "#22d3a5"; WARN = "#f59e0b"; DANGER = "#ef4444"
TEXT    = "#e2eaf5"; MUTED = "#6b85a8"

CAPACITY   = 0.830  # litres (edit to match your tank)
TANK_H_CM  = 10   # total height of tank in cm (edit to match your tank)
ESP32_IP   = "192.168.1.59"   # ← Change to your ESP32's IP address
POLL_SECS  = 5

# ── Shared state ───────────────────────────────────────────
history_level = deque(maxlen=24)
history_time  = deque(maxlen=24)
seed = 65.0
for _ in range(24):
    seed = max(10, min(98, seed + random.uniform(-2, 2)))
    history_level.append(round(seed, 1))
    history_time.append(datetime.now().strftime("%H:%M:%S"))

state = {
    "level":    history_level[-1],
    "distance": 0,
    "temp":     24.0,
    "rssi":     -52,
    "uptime":   0,
    "online":   False,
    "mock":     True,
    "auto_mode": False,
    "auto_on_pct": 25,
    "auto_off_pct": 80,
    "total_consumed": 0.0,
    "pump_start_time": None,
    "pump_start_level": None,
    "pump":     False,  # Pump state
}


# ══════════════════════════════════════════════════════════
class WaterTankApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("AquaSense – Water Tank Monitor")
        self.geometry("1200x760")
        self.minsize(1100, 680)
        self.configure(fg_color=BG)
        self.hist_canvas = None
        self.tank_canvas = None

        self._build_header()
        self._build_body()
        self._build_footer()
        self._build_settings_dialog()

        # Start background poller
        threading.Thread(target=self._poll_esp32, daemon=True).start()
        self.after(500, self._refresh_ui)

    # ── Header ────────────────────────────────────────────
    def _build_header(self):
        hdr = ctk.CTkFrame(self, fg_color=SURFACE, corner_radius=0, height=64)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)

        logo_f = ctk.CTkFrame(hdr, fg_color="transparent")
        logo_f.pack(side="left", padx=24, pady=10)
        ctk.CTkLabel(logo_f, text="💧", font=("Arial", 28)).pack(side="left", padx=(0,10))
        titles = ctk.CTkFrame(logo_f, fg_color="transparent")
        titles.pack(side="left")
        ctk.CTkLabel(titles, text="AquaSense", font=("Arial", 20, "bold"), text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(titles, text="Water Tank Monitoring  |  ESP32 + HC-SR04", font=("Arial", 11), text_color=MUTED).pack(anchor="w")

        right_f = ctk.CTkFrame(hdr, fg_color="transparent")
        right_f.pack(side="right", padx=16)

        self.theme_btn = ctk.CTkButton(right_f, text="🌙", width=40, fg_color=SURFACE,
                                       hover_color=BORDER, command=self._toggle_theme)
        self.theme_btn.pack(side="right", padx=(8,0))

        ctk.CTkButton(right_f, text="⚙ Settings", width=90, fg_color=SURFACE,
                      hover_color=BORDER, command=self._show_settings).pack(side="right", padx=(8,0))

        pill = ctk.CTkFrame(right_f, fg_color=CARD, corner_radius=20)
        pill.pack(side="right")
        self.wifi_dot = ctk.CTkLabel(pill, text="●", font=("Arial", 14), text_color=MUTED)
        self.wifi_dot.pack(side="left", padx=(12, 4))
        self.wifi_lbl = ctk.CTkLabel(pill, text="Connecting…", font=("Arial", 12, "bold"), text_color=MUTED)
        self.wifi_lbl.pack(side="left", padx=(0,14))

    # ── Body ──────────────────────────────────────────────
    def _build_body(self):
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=8)

        self.alert_bar = ctk.CTkLabel(body, text="", font=("Arial", 12, "bold"),
                                      fg_color=CARD, corner_radius=10, text_color=TEXT, height=36)
        self.alert_bar.pack(fill="x", pady=(0, 8))

        cols = ctk.CTkFrame(body, fg_color="transparent")
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=0)
        cols.columnconfigure(1, weight=1)
        cols.rowconfigure(0, weight=1)
        self._build_left(cols)
        self._build_right(cols)

    def _build_left(self, parent):
        left = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=16, width=270)
        left.grid(row=0, column=0, sticky="nsew", padx=(0,12))
        left.pack_propagate(False)

        ctk.CTkLabel(left, text="TANK LEVEL", font=("Arial", 11, "bold"), text_color=MUTED).pack(pady=(18,6))

        self.tank_fig, self.tank_ax = plt.subplots(figsize=(2.2, 3.4))
        self.tank_fig.patch.set_facecolor(CARD)
        self.tank_ax.set_facecolor(CARD)
        self.tank_ax.set_xlim(0, 1); self.tank_ax.set_ylim(0, 100)
        self.tank_ax.axis("off")

        # Tank outline
        self.tank_ax.add_patch(FancyBboxPatch((0.15, 1), 0.7, 95,
            boxstyle="round,pad=0", linewidth=2, edgecolor=BORDER, facecolor="none"))

        for pct in [25, 50, 75]:
            self.tank_ax.axhline(pct, xmin=0.16, xmax=0.84, color=BORDER, linewidth=0.7, linestyle="--")
            self.tank_ax.text(0.88, pct, f"{pct}%", color=MUTED, fontsize=7, va="center")

        self.water_patch = FancyBboxPatch((0.155, 1), 0.69, state["level"] - 1,
            boxstyle="round,pad=0", linewidth=0, facecolor=ACCENT)
        self.tank_ax.add_patch(self.water_patch)

        tc = FigureCanvasTkAgg(self.tank_fig, master=left)
        tc.get_tk_widget().configure(bg=CARD, highlightthickness=0)
        tc.get_tk_widget().pack(padx=10)
        self.tank_canvas = tc

        self.pct_lbl = ctk.CTkLabel(left, text=f"{int(state['level'])}%",
                                    font=("Arial", 42, "bold"), text_color=ACCENT2)
        self.pct_lbl.pack(pady=(4,0))
        self.pct_sub = ctk.CTkLabel(left, text="Normal", font=("Arial", 12), text_color=MUTED)
        self.pct_sub.pack()

        # Controls
        ctk.CTkLabel(left, text="PUMP CONTROLS", font=("Arial", 10, "bold"), text_color=MUTED).pack(pady=(14,0))
        
        self.auto_switch = ctk.CTkSwitch(left, text=f"Auto Mode ({state['auto_on_pct']}%-{state['auto_off_pct']}%)", font=("Arial", 11, "bold"), command=self._on_auto_toggle)
        self.auto_switch.pack(pady=(8, 4))
        
        pump_f = ctk.CTkFrame(left, fg_color="transparent")
        pump_f.pack(pady=4)
        self.btn_pump_on = ctk.CTkButton(pump_f, text="Pump ON", width=80, fg_color=MUTED, command=lambda: self._set_pump(True))
        self.btn_pump_on.pack(side="left", padx=5)
        self.btn_pump_off = ctk.CTkButton(pump_f, text="Pump OFF", width=80, fg_color=DANGER, command=lambda: self._set_pump(False))
        self.btn_pump_off.pack(side="left", padx=5)
        
        self._update_pump_ui()

        ctk.CTkLabel(left, text="SIMULATION", font=("Arial", 10, "bold"), text_color=MUTED).pack(pady=(14,0))
        self.manual_slider = ctk.CTkSlider(left, from_=0, to=100, command=self._on_slider_change)
        self.manual_slider.set(state["level"])
        self.manual_slider.pack(pady=8, padx=20, fill="x")
        
        self.mock_switch = ctk.CTkSwitch(left, text="Enable Mock Simulation", font=("Arial", 11), command=self._on_mock_toggle)
        self.mock_switch.select() # enabled by default
        self.mock_switch.pack(pady=5)

    def _build_right(self, parent):
        right = ctk.CTkFrame(parent, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)

        # Cards
        cards_f = ctk.CTkFrame(right, fg_color="transparent")
        cards_f.grid(row=0, column=0, sticky="ew", pady=(0,10))
        for i in range(5): cards_f.columnconfigure(i, weight=1)
        self.card_level  = self._make_card(cards_f, 0, "💧 Level",    f"{int(state['level'])}%",  "Tank capacity: 830 mL")
        self.card_volume = self._make_card(cards_f, 1, "🪣 Volume",   "—",  "Millilitres remaining")
        self.card_dist   = self._make_card(cards_f, 2, "📡 Distance", "—",  "HC-SR04 reading")
        self.card_consumed = self._make_card(cards_f, 3, "🚿 Consumed", "0 mL",  "Used today")
        self.card_time   = self._make_card(cards_f, 4, "⏳ Time Left", "—",  "Estimated to empty")

        # Chart
        chart_card = ctk.CTkFrame(right, fg_color=CARD, corner_radius=16)
        chart_card.grid(row=1, column=0, sticky="nsew", pady=(0,10))
        chart_hdr = ctk.CTkFrame(chart_card, fg_color="transparent")
        chart_hdr.pack(fill="x", padx=16, pady=(14,0))
        ctk.CTkLabel(chart_hdr, text="📈 Level History (last 24 readings)",
                     font=("Arial", 13, "bold"), text_color=TEXT).pack(side="left")
        self.live_badge = ctk.CTkLabel(chart_hdr, text=" LIVE ", font=("Arial", 10, "bold"),
                     text_color=MUTED, fg_color=SURFACE, corner_radius=8)
        self.live_badge.pack(side="right")

        self.hist_fig, self.hist_ax = plt.subplots(figsize=(6, 2.3))
        self.hist_fig.patch.set_facecolor(CARD)
        self.hist_ax.set_facecolor(CARD)
        hc = FigureCanvasTkAgg(self.hist_fig, master=chart_card)
        hc.get_tk_widget().configure(bg=CARD, highlightthickness=0)
        hc.get_tk_widget().pack(fill="both", expand=True, padx=12, pady=(6,12))
        self.hist_canvas = hc
        self._draw_chart()

        # Status
        status_f = ctk.CTkFrame(right, fg_color="transparent")
        status_f.grid(row=2, column=0, sticky="ew")
        status_f.columnconfigure(0, weight=1); status_f.columnconfigure(1, weight=1)

        wc = ctk.CTkFrame(status_f, fg_color=CARD, corner_radius=16)
        wc.grid(row=0, column=0, sticky="ew", padx=(0,8))
        ctk.CTkLabel(wc, text="📡 Wi-Fi / Network", font=("Arial", 11, "bold"), text_color=MUTED).pack(anchor="w", padx=14, pady=(12,4))
        self.winfo_lbls = {}
        for k, v in [("ESP32 IP", ESP32_IP), ("RSSI", "–"), ("Status", "Connecting…")]:
            r = ctk.CTkFrame(wc, fg_color="transparent"); r.pack(fill="x", padx=14, pady=1)
            ctk.CTkLabel(r, text=k, font=("Arial", 11), text_color=MUTED, width=70, anchor="w").pack(side="left")
            lbl = ctk.CTkLabel(r, text=v, font=("Arial", 11, "bold"), text_color=TEXT, anchor="w")
            lbl.pack(side="left")
            self.winfo_lbls[k] = lbl
        ctk.CTkFrame(wc, fg_color="transparent", height=10).pack()

        dc = ctk.CTkFrame(status_f, fg_color=CARD, corner_radius=16)
        dc.grid(row=0, column=1, sticky="ew")
        ctk.CTkLabel(dc, text="⏱ Sensor Info", font=("Arial", 11, "bold"), text_color=MUTED).pack(anchor="w", padx=14, pady=(12,4))
        self.dinfo_lbls = {}
        for k, v in [("Last Update", "–"), ("Temperature", "–"), ("Uptime", "–"), ("Sensor", "HC-SR04")]:
            r = ctk.CTkFrame(dc, fg_color="transparent"); r.pack(fill="x", padx=14, pady=1)
            ctk.CTkLabel(r, text=k, font=("Arial", 11), text_color=MUTED, width=80, anchor="w").pack(side="left")
            lbl = ctk.CTkLabel(r, text=v, font=("Arial", 11, "bold"), text_color=TEXT, anchor="w")
            lbl.pack(side="left")
            self.dinfo_lbls[k] = lbl
        ctk.CTkFrame(dc, fg_color="transparent", height=10).pack()

    def _make_card(self, parent, col, label, value, sub):
        card = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=16)
        card.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 8, 0))
        ctk.CTkLabel(card, text=label, font=("Arial", 11, "bold"), text_color=MUTED).pack(anchor="w", padx=14, pady=(12,2))
        lbl = ctk.CTkLabel(card, text=value, font=("Arial", 26, "bold"), text_color=ACCENT2)
        lbl.pack(anchor="w", padx=14)
        ctk.CTkLabel(card, text=sub, font=("Arial", 10), text_color=MUTED).pack(anchor="w", padx=14, pady=(0,12))
        return lbl

    def _build_footer(self):
        foot = ctk.CTkFrame(self, fg_color=SURFACE, corner_radius=0, height=30)
        foot.pack(fill="x", side="bottom")
        foot.pack_propagate(False)
        self.footer_lbl = ctk.CTkLabel(foot,
            text=f"AquaSense v1.0  |  ESP32 IP: {ESP32_IP}  |  Polling every {POLL_SECS}s",
            font=("Arial", 10), text_color=MUTED)
        self.footer_lbl.pack(expand=True)

    def _build_settings_dialog(self):
        self.settings_win = None

    def _show_settings(self):
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.focus(); return
        win = ctk.CTkToplevel(self)
        win.title("Settings"); win.geometry("420x440")
        win.configure(fg_color=SURFACE)
        self.settings_win = win

        ctk.CTkLabel(win, text="ESP32 Connection Settings", font=("Arial", 15, "bold"), text_color=TEXT).pack(pady=(20,16))

        f = ctk.CTkFrame(win, fg_color="transparent"); f.pack(fill="x", padx=30)
        ctk.CTkLabel(f, text="ESP32 IP Address:", text_color=MUTED, anchor="w").pack(fill="x")
        ip_entry = ctk.CTkEntry(f, placeholder_text="e.g. 192.168.1.45")
        ip_entry.insert(0, ESP32_IP); ip_entry.pack(fill="x", pady=(4,12))

        ctk.CTkLabel(f, text="Tank Capacity (mL):", text_color=MUTED, anchor="w").pack(fill="x")
        cap_entry = ctk.CTkEntry(f, placeholder_text="2500")
        cap_entry.insert(0, str(CAPACITY)); cap_entry.pack(fill="x", pady=(4,12))
        
        ctk.CTkLabel(f, text="Auto ON Threshold (%):", text_color=MUTED, anchor="w").pack(fill="x")
        on_entry = ctk.CTkEntry(f)
        on_entry.insert(0, str(state["auto_on_pct"])); on_entry.pack(fill="x", pady=(4,12))
        
        ctk.CTkLabel(f, text="Auto OFF Threshold (%):", text_color=MUTED, anchor="w").pack(fill="x")
        off_entry = ctk.CTkEntry(f)
        off_entry.insert(0, str(state["auto_off_pct"])); off_entry.pack(fill="x", pady=(4,12))

        def save():
            global ESP32_IP, CAPACITY
            ESP32_IP = ip_entry.get().strip()
            try: CAPACITY = int(cap_entry.get())
            except: pass
            try: state["auto_on_pct"] = int(on_entry.get())
            except: pass
            try: state["auto_off_pct"] = int(off_entry.get())
            except: pass
            
            self.auto_switch.configure(text=f"Auto Mode ({state['auto_on_pct']}%-{state['auto_off_pct']}%)")
            self.footer_lbl.configure(text=f"AquaSense v1.0  |  ESP32 IP: {ESP32_IP}  |  Polling every {POLL_SECS}s")
            self.winfo_lbls["ESP32 IP"].configure(text=ESP32_IP)
            win.destroy()

        ctk.CTkButton(f, text="Save & Reconnect", fg_color=ACCENT, hover_color="#0284c7", command=save).pack(fill="x")
        
    def _toggle_theme(self):
        current = ctk.get_appearance_mode()
        if current == "Dark":
            ctk.set_appearance_mode("Light")
            self.theme_btn.configure(text="☀️")
            messagebox.showinfo("Theme Support", "Note: Chart colors require a restart to fully apply light mode.")
        else:
            ctk.set_appearance_mode("Dark")
            self.theme_btn.configure(text="🌙")

    def _set_level(self, new_level):
        if state["level"] > new_level:
            diff = state["level"] - new_level
            state["total_consumed"] += (diff / 100.0) * CAPACITY
        state["level"] = new_level
        
        # Permanent Overflow Protection (triggers in Manual and Auto mode)
        if state["level"] >= 99.0 and state["pump"]:
            self._update_pump_state(False)
            self._update_pump_ui()
            self._send_pump_cmd()
            print("Overflow Protection Activated! Pump forced OFF at 99%.")
        
    def _update_pump_state(self, turn_on):
        if turn_on and not state["pump"]:
            state["pump_start_time"] = time.time()
            state["pump_start_level"] = state["level"]
        elif not turn_on:
            state["pump_start_time"] = None
            state["pump_start_level"] = None
        state["pump"] = turn_on
        
    def _log_data(self):
        try:
            file_exists = os.path.isfile("water_tank_log.csv")
            with open("water_tank_log.csv", "a", newline="") as f:
                writer = csv.writer(f)
                if not file_exists:
                    writer.writerow(["Timestamp", "Level_Pct", "Distance_cm", "Temp_C", "RSSI", "Pump_ON"])
                writer.writerow([datetime.now().strftime("%Y-%m-%d %H:%M:%S"), round(state["level"], 2), state["distance"], state["temp"], state["rssi"], int(state["pump"])])
        except Exception: pass

    # ── ESP32 HTTP Polling ─────────────────────────────────
    def _poll_esp32(self):
        """Runs in background thread. Hits ESP32 /data every POLL_SECS seconds."""
        log_counter = 0
        while True:
            # Pump Safety Check (Dry Run Protection)
            if state["pump"] and state["pump_start_time"]:
                if time.time() - state["pump_start_time"] > 600: # 10 minutes
                    if state["level"] < state["pump_start_level"] + 1.0:
                        self._update_pump_state(False)
                        self._update_pump_ui()
                        self._send_pump_cmd()
                        if state["auto_mode"]:
                            self.auto_switch.deselect()
                            self._on_auto_toggle()
                        messagebox.showerror("Safety Alert", "Pump ran for 10 minutes without water level rising! Shutting down pump to prevent dry run.")
                        
            if state["mock"]:
                self._check_auto_mode()
                if state["pump"]:
                    new_val = min(100.0, state["level"] + 5.0)
                    self._set_level(new_val)
                    state["distance"] = TANK_H_CM * (1.0 - (new_val / 100.0))
                    history_level.append(round(state["level"], 1))
                    history_time.append(datetime.now().strftime("%H:%M:%S"))
                    self._check_auto_mode()
            else:
                try:
                    r = requests.get(f"http://{ESP32_IP}/data", timeout=3)
                    if r.status_code == 200:
                        d = r.json()
                        self._set_level(float(d.get("level", state["level"])))
                        state["distance"] = float(d.get("distance", 0))
                        state["temp"]     = float(d.get("temperature", state["temp"]))
                        state["rssi"]     = int(d.get("rssi",    state["rssi"]))
                        state["uptime"]   = int(d.get("uptime",  state["uptime"]))
                        
                        self._check_auto_mode()
                        
                        # Update pump state if changed remotely
                        esp_pump = bool(d.get("pump", False))
                        if not state["auto_mode"] and esp_pump != state["pump"]:
                            self._update_pump_state(esp_pump)
                            self._update_pump_ui()

                        state["online"]   = True
                        history_level.append(round(state["level"], 1))
                        history_time.append(datetime.now().strftime("%H:%M:%S"))
                    else:
                        state["online"] = False
                except Exception:
                    state["online"] = False
                    
            log_counter += 1
            if log_counter >= (60 / POLL_SECS): # Log every 1 minute
                self._log_data()
                log_counter = 0
                
            time.sleep(POLL_SECS)

    def _show_low_water_popup(self, lvl):
        if hasattr(self, "low_water_win") and self.low_water_win and self.low_water_win.winfo_exists():
            return
            
        win = ctk.CTkToplevel(self)
        win.title("Low Water Alert")
        win.geometry("350x180")
        win.configure(fg_color=SURFACE)
        win.attributes("-topmost", True)
        self.low_water_win = win
        
        ctk.CTkLabel(win, text="🚨 CRITICAL LOW WATER 🚨", font=("Arial", 16, "bold"), text_color=DANGER).pack(pady=(20, 10))
        ctk.CTkLabel(win, text=f"Tank level has dropped to {int(lvl)}%.\nPlease turn on the pump or enable Auto Mode.", font=("Arial", 12), text_color=TEXT, wraplength=300).pack(pady=5)
        ctk.CTkButton(win, text="Dismiss", fg_color=CARD, hover_color=BORDER, command=win.destroy).pack(pady=15)

    # ── UI Refresh ────────────────────────────────────────
    def _refresh_ui(self):
        lvl  = state["level"]
        vol_ml  = int((lvl / 100 * CAPACITY) * 1000)
        online = state["online"]

        # Wi-Fi pill
        if online:
            self.wifi_dot.configure(text_color=SUCCESS)
            self.wifi_lbl.configure(text="Connected  ✓", text_color=SUCCESS)
            self.live_badge.configure(text=" LIVE ", text_color=ACCENT2)
        else:
            self.wifi_dot.configure(text_color=DANGER)
            self.wifi_lbl.configure(text="Offline – retrying…", text_color=DANGER)
            self.live_badge.configure(text=" OFFLINE ", text_color=DANGER)

        # Tank fill
        water_col = DANGER if lvl <= 15 else (WARN if lvl <= 30 else ACCENT)
        self.water_patch.set_height(max(0.5, lvl - 1))
        self.water_patch.set_facecolor(water_col)
        if self.tank_canvas: self.tank_canvas.draw_idle()

        # Big % label
        self.pct_lbl.configure(text=f"{int(lvl)}%", text_color=water_col)
        self.pct_sub.configure(text=self._status_label(lvl))

        # Cards
        self.card_level.configure(text=f"{int(lvl)}%")
        self.card_volume.configure(text=f"{vol_ml:,} mL")
        self.card_dist.configure(text=f"{state['distance']:.1f} cm")
        self.card_consumed.configure(text=f"{int(state['total_consumed'] * 1000):,} mL")
        
        if state["mock"]:
            self.manual_slider.set(lvl)
        
        # Time until empty
        if len(history_level) > 10:
            drop_rate = history_level[0] - history_level[-1] # % drop over the window
            if drop_rate > 0.5 and not state["pump"]:
                mins_passed = len(history_level) * POLL_SECS / 60.0
                rate_per_min = drop_rate / mins_passed
                mins_left = lvl / rate_per_min
                h, m = divmod(int(mins_left), 60)
                self.card_time.configure(text=f"{h}h {m}m")
            else:
                self.card_time.configure(text="Stable")
        else:
            self.card_time.configure(text="—")

        # Alert bar
        if not online:
            self.alert_bar.configure(text="🔴  Cannot reach ESP32. Check IP address or Wi-Fi connection.",
                                     fg_color="#2a0a0a", text_color="#fca5a5")
        elif lvl <= 15:
            self.alert_bar.configure(text="🚨  CRITICAL: Tank below 15%! Refill immediately.",
                                     fg_color="#3b0d0d", text_color="#fca5a5")
            if not state.get("low_water_alert_shown", False):
                state["low_water_alert_shown"] = True
                self._show_low_water_popup(lvl)
        elif lvl <= 30:
            self.alert_bar.configure(text=f"⚠️  Warning: Tank low ({int(lvl)}%). Refill soon.",
                                     fg_color="#3b2108", text_color="#fcd34d")
            state["low_water_alert_shown"] = False
        else:
            self.alert_bar.configure(text=f"✅  Tank level normal ({int(lvl)}%). No action required.",
                                     fg_color="#0a2e24", text_color="#6ee7d5")
            state["low_water_alert_shown"] = False

        # Status cards
        now = datetime.now().strftime("%H:%M:%S")
        self.winfo_lbls["ESP32 IP"].configure(text=ESP32_IP)
        self.winfo_lbls["RSSI"].configure(text=f"{state['rssi']} dBm")
        self.winfo_lbls["Status"].configure(
            text="Online ✓" if online else "Offline ✗",
            text_color=SUCCESS if online else DANGER)
        self.dinfo_lbls["Last Update"].configure(text=now)
        self.dinfo_lbls["Temperature"].configure(text=f"{state['temp']:.1f} °C")
        self.dinfo_lbls["Uptime"].configure(text=self._fmt_uptime(state["uptime"]))

        # Chart
        self._draw_chart()

        self.after(2000, self._refresh_ui)   # refresh display every 2s

    def _draw_chart(self):
        ax = self.hist_ax; ax.clear()
        ax.set_facecolor(CARD)
        ys = list(history_level)
        xs = list(range(len(ys)))
        ax.fill_between(xs, ys, alpha=0.25, color=ACCENT)
        ax.plot(xs, ys, color=ACCENT2, linewidth=2, marker="o", markersize=3, markerfacecolor=ACCENT)
        ax.set_ylim(0, 100); ax.set_xlim(0, max(23, len(ys)-1))
        ax.set_ylabel("Level %", color=MUTED, fontsize=9)
        ax.tick_params(colors=MUTED, labelsize=8)
        for spine in ax.spines.values(): spine.set_color(BORDER)
        self.hist_fig.tight_layout(pad=0.4)
        if self.hist_canvas: self.hist_canvas.draw_idle()

    def _status_label(self, l):
        if l <= 15: return "⛔ Critical Low"
        if l <= 30: return "⚠️ Low"
        if l >= 90: return "💧 Full"
        return "✅ Normal"

    def _fmt_uptime(self, s):
        h, r = divmod(int(s), 3600); m, s = divmod(r, 60)
        return (f"{h}h " if h else "") + (f"{m}m " if m else "") + f"{s}s"

    def _on_slider_change(self, value):
        if state["mock"]:
            self._set_level(float(value))
            state["distance"] = TANK_H_CM * (1.0 - (float(value) / 100.0))
            
            # Update history quickly for mock mode
            history_level.append(round(state["level"], 1))
            history_time.append(datetime.now().strftime("%H:%M:%S"))
            
            self._check_auto_mode()

    def _on_mock_toggle(self):
        state["mock"] = bool(self.mock_switch.get())
        if state["mock"]:
            state["online"] = True
            self._on_slider_change(self.manual_slider.get())
        else:
            state["online"] = False # will reconnect in polling loop

    def _update_pump_ui(self):
        if state["pump"]:
            self.btn_pump_on.configure(fg_color=SUCCESS, text_color=BG)
            self.btn_pump_off.configure(fg_color=MUTED, text_color=TEXT)
        else:
            self.btn_pump_on.configure(fg_color=MUTED, text_color=TEXT)
            self.btn_pump_off.configure(fg_color=DANGER, text_color=TEXT)
            
        if state["auto_mode"]:
            self.btn_pump_on.configure(state="disabled")
            self.btn_pump_off.configure(state="disabled")
        else:
            self.btn_pump_on.configure(state="normal")
            self.btn_pump_off.configure(state="normal")

    def _set_pump(self, turn_on):
        if state["auto_mode"]: return
        if state["pump"] == turn_on: return
        self._update_pump_state(turn_on)
        self._update_pump_ui()
        self._send_pump_cmd()

    def _send_pump_cmd(self):
        if not state["mock"]:
            def send_cmd():
                try:
                    val = "1" if state["pump"] else "0"
                    requests.get(f"http://{ESP32_IP}/pump?state={val}", timeout=2)
                except: pass
            threading.Thread(target=send_cmd).start()

    def _on_auto_toggle(self):
        state["auto_mode"] = int(self.auto_switch.get()) == 1
        self._update_pump_ui()
        self._check_auto_mode()
        
    def _check_auto_mode(self):
        if not state["auto_mode"]: return
        changed = False
        if state["level"] <= state["auto_on_pct"] and not state["pump"]:
            self._update_pump_state(True)
            changed = True
        elif state["level"] >= state["auto_off_pct"] and state["pump"]:
            self._update_pump_state(False)
            changed = True
            
        if changed:
            self._update_pump_ui()
            self._send_pump_cmd()


# ── Run ────────────────────────────────────────────────────
if __name__ == "__main__":
    app = WaterTankApp()
    app.mainloop()
