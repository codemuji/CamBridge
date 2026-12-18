"""Desktop control window (Tkinter) — PRD section 3/5.

Owns the user-facing controls that used to live in the terminal: QR pairing
with expiry/regenerate, live preview (throttled ~10 FPS), status, stats and
Stop/Quit. Runs on the main thread; all CamBridge state lives in StreamHub,
so this module is purely a view + a few commands.

Resource rule: Tkinter must own the main thread. ``run --ui`` therefore runs
the HTTP server and output loop on worker threads and calls
``DesktopApp.run()`` here.

Visual language mirrors the phone web UI (web/check.css): dark neutral
surfaces, one blue accent, status pill that goes green while frames flow.
Tkinter can't do CSS motion, so "polish" here means consistent spacing,
hover feedback and clear hierarchy rather than animation.
"""

from __future__ import annotations

import time
import tkinter as tk

import numpy as np
import qrcode
from PIL import Image, ImageTk

from .frames import LatestFrameSlot  # noqa: F401  (documents slot type)
from .hub import StreamHub

PREVIEW_MAX_W = 360
PREVIEW_MS = 100          # ~10 FPS throttled preview (PRD §5)
STATS_MS = 500
QR_TTL_S = 60.0

# Palette — keep in sync with web/check.css :root
BG = "#0b0d10"
SURFACE = "#14181d"
SURFACE_2 = "#1a1f26"
BORDER = "#262c34"
TEXT = "#eceff3"
TEXT_DIM = "#98a2ad"
TEXT_FAINT = "#6b7480"
ACCENT = "#5b8cff"
ACCENT_HOVER = "#6b9bff"
DANGER = "#f87171"
DANGER_BG = "#2a1719"
LIVE = "#34d399"
WARN = "#fbbf24"

FONT = "Segoe UI"
MONO = "Cascadia Mono"


def _bgr_to_photo(frame: np.ndarray, max_w: int = PREVIEW_MAX_W):
    """BGR ndarray -> ImageTk.PhotoImage, aspect preserved."""
    rgb = frame[:, :, ::-1]
    img = Image.fromarray(rgb, "RGB")
    w, h = img.size
    if w > max_w:
        img = img.resize((max_w, round(h * max_w / w)),
                         Image.Resampling.BILINEAR)
    return ImageTk.PhotoImage(img)


class _Button(tk.Button):
    """Flat dark button with hover/press feedback (no ttk chrome)."""

    def __init__(self, master, text, command, kind="default", **kw):
        self._kind = kind
        self._command = command
        super().__init__(
            master, text=text, command=self._run,
            relief="flat", bd=0, cursor="hand2",
            font=(FONT, 10, "bold"), pady=10,
            activeforeground=TEXT, activebackground=SURFACE_2,
            highlightthickness=0, **kw)
        self._apply(SURFACE_2)
        self.bind("<Enter>", lambda e: self._apply(self._hover()))
        self.bind("<Leave>", lambda e: self._apply(self._rest()))

    def _colors(self, bg):
        if self._kind == "primary":
            return bg, "#ffffff"
        if self._kind == "danger":
            return (DANGER_BG if bg == SURFACE_2 else "#3a1d20"), DANGER
        return bg, TEXT

    def _rest(self):
        return SURFACE_2

    def _hover(self):
        return {"primary": ACCENT_HOVER, "danger": "#3a1d20"}.get(
            self._kind, "#21262e")

    def _apply(self, bg):
        bg, fg = self._colors(bg)
        self.configure(bg=bg, fg=fg,
                       activebackground=self._hover(), activeforeground=fg)

    def _run(self):
        self._command()


class DesktopApp:
    def __init__(self, hub: StreamHub, base_url: str,
                 on_quit, out_stats=None,
                 cert_note: str = "") -> None:
        self.hub = hub
        self.base_url = base_url
        self.on_quit = on_quit
        self.out_stats = out_stats
        self._photo = None      # keep reference or Tk GCs the image
        self._qr_photo = None
        self._status_tone = "dim"
        self._last_in = 0
        self._last_out = 0
        self._last_t = time.monotonic()
        self._last_drops = 0
        self._last_sent = 0
        self._age_sum_prev = 0.0
        self._slate_prev = 0

        self.root = tk.Tk()
        self.root.title("CamBridge")
        self.root.resizable(False, False)
        self.root.configure(bg=BG)
        try:
            self.root.iconbitmap(default="")  # no-op safeguard
        except Exception:
            pass

        self._build()
        self._new_qr()
        self.root.protocol("WM_DELETE_WINDOW", self._quit)
        self.root.after(PREVIEW_MS, self._tick_preview)
        self.root.after(STATS_MS, self._tick_stats)

    # ---- layout -----------------------------------------------------------

    def _card(self, master) -> tk.Frame:
        f = tk.Frame(master, bg=SURFACE, highlightbackground=BORDER,
                     highlightthickness=1)
        return f

    def _build(self) -> None:
        outer = tk.Frame(self.root, bg=BG)
        outer.pack(fill="both", expand=True, padx=18, pady=16)

        # Brand row: accent dot + wordmark
        brand = tk.Frame(outer, bg=BG)
        brand.pack(fill="x", pady=(0, 2))
        dot = tk.Canvas(brand, width=12, height=12, bg=BG,
                        highlightthickness=0)
        dot.create_oval(1, 1, 11, 11, fill=ACCENT, outline="")
        dot.pack(side="left", padx=(0, 8))
        tk.Label(brand, text="CamBridge", bg=BG, fg=TEXT,
                 font=(FONT, 13, "bold")).pack(side="left")
        tk.Label(brand, text=self.base_url, bg=BG, fg=TEXT_FAINT,
                 font=(MONO, 8)).pack(side="left", padx=(10, 0))

        # Status pill: dot + text on a surface chip
        pill = tk.Frame(outer, bg=SURFACE_2, padx=12, pady=7)
        pill.pack(fill="x", pady=(10, 12))
        self._status_dot = tk.Canvas(pill, width=9, height=9, bg=SURFACE_2,
                                     highlightthickness=0)
        self._status_item = self._status_dot.create_oval(
            1, 1, 8, 8, fill=TEXT_FAINT, outline="")
        self._status_dot.pack(side="left", padx=(0, 8))
        self.status_var = tk.StringVar(value="Waiting for phone…")
        tk.Label(pill, textvariable=self.status_var, bg=SURFACE_2, fg=TEXT_DIM,
                 font=(FONT, 10, "bold")).pack(side="left")
        self._set_status_tone("dim")

        # Preview card — fixed 16:9 stage so it doesn't collapse pre-stream
        prev_card = self._card(outer)
        prev_card.pack(fill="x", pady=(0, 12))
        stage = tk.Frame(prev_card, bg="#000", width=620, height=349)
        stage.pack_propagate(False)
        stage.pack(padx=1, pady=1)
        self.preview_label = tk.Label(stage, bg="#000",
                                      highlightthickness=0)
        self.preview_label.place(relx=0.5, rely=0.5, anchor="center")
        self._preview_empty = tk.Label(
            stage, text="No signal — waiting for phone",
            bg="#000", fg="#3a4048", font=(FONT, 10))
        self._preview_empty.place(relx=0.5, rely=0.5, anchor="center")

        # QR card
        qr_card = self._card(outer)
        qr_card.pack(fill="x", pady=(0, 12))
        inner = tk.Frame(qr_card, bg=SURFACE, padx=12, pady=12)
        inner.pack(fill="x")

        self.qr_label = tk.Label(inner, bg=SURFACE)
        self.qr_label.pack(side="left")
        right = tk.Frame(inner, bg=SURFACE)
        right.pack(side="left", padx=(14, 0), fill="both", expand=True)

        tk.Label(right, text="PAIR WITH IPHONE", bg=SURFACE, fg=TEXT_FAINT,
                 font=(FONT, 8, "bold")).pack(anchor="w")
        self.qr_var = tk.StringVar(value="")
        tk.Label(right, textvariable=self.qr_var, bg=SURFACE, fg=TEXT_DIM,
                 font=(FONT, 9), wraplength=170, justify="left").pack(
            anchor="w", pady=(2, 10))

        btn_row = tk.Frame(right, bg=SURFACE)
        btn_row.pack(fill="x")
        _Button(btn_row, "New QR code", self._new_qr).pack(
            side="left", fill="x", expand=True, padx=(0, 5))
        _Button(btn_row, "Stop stream", self._stop_stream,
                kind="danger").pack(side="left", fill="x", expand=True,
                                    padx=(5, 0))

        # Stats footer
        self.stats_var = tk.StringVar(value="in — fps · out — fps")
        tk.Label(outer, textvariable=self.stats_var, bg=BG, fg=TEXT_FAINT,
                 font=(MONO, 8), anchor="w").pack(fill="x", pady=(2, 0))

        quit_row = tk.Frame(outer, bg=BG)
        quit_row.pack(fill="x", pady=(10, 0))
        _Button(quit_row, "Quit CamBridge", self._quit).pack(
            side="right")

    # ---- pairing ---------------------------------------------------------

    def _new_qr(self) -> None:
        ticket = self.hub.issue_ticket()
        url = self.hub.pair_url(self.base_url, ticket)
        img = qrcode.make(url, box_size=6, border=1)
        self._qr_photo = ImageTk.PhotoImage(img)
        self.qr_label.configure(image=self._qr_photo)
        self.qr_var.set(f"Scan within {int(QR_TTL_S)} s — regenerating "
                        "kills the old code.")

    # ---- commands ---------------------------------------------------------

    def _stop_stream(self) -> None:
        self.hub.request_stop()
        self._set_status("Stream stopped — issue a new QR to re-pair", "warn")

    def _set_status(self, text: str, tone: str = "dim") -> None:
        self.status_var.set(text)
        self._status_tone = tone
        self._set_status_tone(tone)

    def _set_status_tone(self, tone: str) -> None:
        colors = {"live": LIVE, "warn": WARN, "err": DANGER, "dim": TEXT_FAINT}
        self._status_dot.itemconfigure(
            self._status_item, fill=colors.get(tone, TEXT_FAINT))

    def _quit(self) -> None:
        self.root.destroy()
        self.on_quit()

    # ---- polling -----------------------------------------------------------

    def _tick_preview(self) -> None:
        try:
            rec = self.hub.slot.get()
            if rec is not None:
                self._photo = _bgr_to_photo(rec.bgr)
                self.preview_label.configure(image=self._photo)
                self._preview_empty.place_forget()
        except Exception:
            pass
        self.root.after(PREVIEW_MS, self._tick_preview)

    def _tick_stats(self) -> None:
        try:
            now = time.monotonic()
            dt = now - self._last_t
            if dt >= 0.5:
                din = self.hub.frames_received - self._last_in
                dout = (self.out_stats.sent - self._last_out
                        if self.out_stats else 0)
                drops = self.hub.slot.dropped + self.hub.slot.rejected
                age = (1000.0 * (self.out_stats.age_sum - self._age_sum_prev)
                       / max(1, self.out_stats.sent - self._last_sent)
                       if self.out_stats else 0.0)
                slate = (self.out_stats.slate - self._slate_prev
                         if self.out_stats else 0)
                self.stats_var.set(
                    f"in {din / dt:5.1f} fps · out {dout / dt:5.1f} fps"
                    f" · drops {drops - self._last_drops}"
                    f" · slate {slate} · age {age:4.0f} ms")
                if din > 0 and self._status_tone != "live":
                    self._set_status("Live — streaming to OBS Virtual Camera",
                                     "live")
                self._last_in = self.hub.frames_received
                self._last_out = (self.out_stats.sent
                                  if self.out_stats else 0)
                self._age_sum_prev = (self.out_stats.age_sum
                                      if self.out_stats else 0.0)
                self._slate_prev = (self.out_stats.slate
                                    if self.out_stats else 0)
                self._last_sent = (self.out_stats.sent
                                   if self.out_stats else 0)
                self._last_drops = drops
                self._last_t = now
        except Exception:
            pass
        self.root.after(STATS_MS, self._tick_stats)

    def run(self) -> None:
        self.root.mainloop()
