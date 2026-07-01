"""
Sound Tester - A lightweight Windows utility to test your volume level.
Synthesizes pleasant sounds in-memory. No external files needed.
"""

import tkinter as tk
from tkinter import ttk
import wave
import struct
import math
import io
import winsound
import threading
import ctypes
import tempfile
import os
import atexit

# Crisp rendering on high-DPI displays
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


# ---------------------------------------------------------------------------
#  Sound synthesis
# ---------------------------------------------------------------------------

SAMPLE_RATE = 44100


def _envelope(t, duration, attack, decay, sustain, release):
    """ADSR amplitude envelope."""
    if t < attack:
        return t / attack if attack > 0 else 1.0
    if t < attack + decay:
        return 1.0 - (1.0 - sustain) * (t - attack) / decay
    if t < duration - release:
        return sustain
    if release > 0:
        return sustain * max(0.0, (duration - t) / release)
    return 0.0


def _to_wav(samples):
    """Convert float samples (-1..1) to in-memory WAV bytes."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        clamped = [int(max(-1.0, min(1.0, s)) * 32767) for s in samples]
        wf.writeframes(struct.pack(f"<{len(clamped)}h", *clamped))
    return buf.getvalue()


def _add_reverb(samples, delay_ms=40, decay=0.25, echoes=4):
    """Simple delay-line reverb for a sense of space."""
    delay = int(SAMPLE_RATE * delay_ms / 1000)
    out = list(samples) + [0.0] * (delay * echoes)
    for e in range(1, echoes + 1):
        amp = decay ** e
        offset = delay * e
        for i in range(len(samples)):
            out[i + offset] += samples[i] * amp
    peak = max(abs(x) for x in out) or 1.0
    return [x / peak * 0.85 for x in out]


def _synth_tone(freq, duration, volume=0.4,
                attack=0.01, decay=0.2, sustain=0.2, release=0.3,
                harmonics=None):
    """Synthesize a tone with harmonics and ADSR envelope."""
    n = int(SAMPLE_RATE * duration)
    norm = 1.0 + (sum(h[1] for h in harmonics) if harmonics else 0.0)
    two_pi = 2.0 * math.pi
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        val = math.sin(two_pi * freq * t)
        if harmonics:
            for mult, h_amp in harmonics:
                val += h_amp * math.sin(two_pi * freq * mult * t)
        env = _envelope(t, duration, attack, decay, sustain, release)
        out.append(val / norm * env * volume)
    return out


# --- Individual sound generators ---

def make_soft_chime():
    """Warm notification chime at A5 (880 Hz)."""
    s = _synth_tone(880, 0.7, 0.4,
                    attack=0.008, decay=0.2, sustain=0.15, release=0.4,
                    harmonics=[(2, 0.25), (3, 0.08), (0.5, 0.12)])
    return _to_wav(_add_reverb(s))


def make_crystal_ping():
    """Bright, clear ping at E6 (1318 Hz)."""
    s = _synth_tone(1318.5, 0.4, 0.35,
                    attack=0.003, decay=0.1, sustain=0.05, release=0.2,
                    harmonics=[(2, 0.15), (4, 0.05)])
    return _to_wav(_add_reverb(s, delay_ms=30, decay=0.2))


def make_warm_tone():
    """Rich, soothing tone at A4 (440 Hz) with full harmonics."""
    s = _synth_tone(440, 1.0, 0.4,
                    attack=0.05, decay=0.3, sustain=0.25, release=0.4,
                    harmonics=[(2, 0.35), (3, 0.15), (4, 0.08), (0.5, 0.2)])
    return _to_wav(_add_reverb(s, delay_ms=50, decay=0.3))


def make_water_drop():
    """Quick, bubbly frequency-sweep drop."""
    n = int(SAMPLE_RATE * 0.3)
    out = []
    phase = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = 1500 - 900 * (t / 0.3) ** 0.5
        phase += 2 * math.pi * freq / SAMPLE_RATE
        out.append(math.sin(phase) * 0.4 * math.exp(-t * 10))
    return _to_wav(_add_reverb(out, delay_ms=35, decay=0.3))


def make_zen_bell():
    """Long, resonant meditation-bell tone at C5 (528 Hz)."""
    s = _synth_tone(528, 2.0, 0.35,
                    attack=0.005, decay=0.4, sustain=0.08, release=1.2,
                    harmonics=[(2, 0.4), (3, 0.25), (4.16, 0.08), (5.43, 0.04)])
    return _to_wav(_add_reverb(s, delay_ms=55, decay=0.3, echoes=5))


# Each entry: (display name, generator function)
SOUND_CATALOG = [
    ("Soft Chime",   make_soft_chime),
    ("Crystal Ping", make_crystal_ping),
    ("Warm Tone",    make_warm_tone),
    ("Water Drop",   make_water_drop),
    ("Zen Bell",     make_zen_bell),
]


# ---------------------------------------------------------------------------
#  GUI
# ---------------------------------------------------------------------------

class SoundTesterApp:
    ACCENT = "#0078D4"
    BG = "#f5f5f5"
    BTN_BG = "#ffffff"
    BTN_HOVER = "#e5f0fb"
    BTN_FG = "#1a1a1a"

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Sound Tester")
        self.root.configure(bg=self.BG)
        self.root.resizable(False, False)

        self._wav_files = {}  # name -> temp file path
        self._buttons = []    # tk.Button references
        self._temp_dir = tempfile.mkdtemp(prefix="soundtester_")
        atexit.register(self._cleanup_temp)
        self._build_ui()

        # Center window on screen
        self.root.update_idletasks()
        w = self.root.winfo_reqwidth()
        h = self.root.winfo_reqheight()
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 2
        self.root.geometry(f"+{x}+{y}")

        # Generate sounds off the main thread so the window appears instantly
        threading.Thread(target=self._generate_all, daemon=True).start()

    # --- UI construction ---

    def _build_ui(self):
        # Blue header bar
        header = tk.Frame(self.root, bg=self.ACCENT, height=56)
        header.pack(fill="x")
        header.pack_propagate(False)

        tk.Label(
            header, text="\u266B  Sound Tester",
            font=("Segoe UI", 14, "bold"), fg="white", bg=self.ACCENT,
        ).pack(anchor="w", padx=14, pady=(12, 0))
        tk.Label(
            header, text="Test your volume level",
            font=("Segoe UI", 8), fg="#B8D4ED", bg=self.ACCENT,
        ).pack(anchor="w", padx=14)

        # Button area
        body = tk.Frame(self.root, bg=self.BG)
        body.pack(fill="both", expand=True, padx=14, pady=10)

        for idx, (name, _) in enumerate(SOUND_CATALOG):
            btn = tk.Button(
                body,
                text=f"  \u25B6   {name}",
                font=("Segoe UI", 11),
                bg=self.BTN_BG, fg=self.BTN_FG,
                activebackground=self.BTN_HOVER,
                activeforeground=self.BTN_FG,
                relief="solid", bd=1,
                anchor="w", cursor="hand2",
                height=2,
                state="disabled",
                command=lambda n=name: self._play(n),
            )
            btn.pack(fill="x", pady=3)

            # Hover highlight
            btn.bind("<Enter>", lambda e, b=btn: b.configure(bg=self.BTN_HOVER))
            btn.bind("<Leave>", lambda e, b=btn: b.configure(bg=self.BTN_BG))

            # Keyboard shortcut: 1-5
            self.root.bind(str(idx + 1), lambda e, n=name: self._play(n))

            self._buttons.append(btn)

        # Status line
        self._status = tk.Label(
            body, text="Generating sounds\u2026",
            font=("Segoe UI", 8), fg="#aaaaaa", bg=self.BG,
        )
        self._status.pack(pady=(8, 0))

        # Always-on-top toggle
        self._on_top = tk.BooleanVar(value=False)
        tk.Checkbutton(
            body, text="Always on top", variable=self._on_top,
            font=("Segoe UI", 9), bg=self.BG, fg="#555555",
            activebackground=self.BG, selectcolor="white",
            command=self._toggle_on_top,
        ).pack(pady=(4, 0))

    # --- Sound generation (runs in background thread) ---

    def _generate_all(self):
        for name, gen_fn in SOUND_CATALOG:
            wav_bytes = gen_fn()
            safe_name = name.replace(" ", "_").lower()
            path = os.path.join(self._temp_dir, f"{safe_name}.wav")
            with open(path, "wb") as f:
                f.write(wav_bytes)
            self._wav_files[name] = path
        self.root.after(0, self._on_sounds_ready)

    def _on_sounds_ready(self):
        for btn in self._buttons:
            btn.configure(state="normal")
        self._status.configure(text="Press a button or key 1\u20135")

    # --- Playback ---

    def _play(self, name):
        path = self._wav_files.get(name)
        if path:
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)

    # --- Misc ---

    def _cleanup_temp(self):
        for path in self._wav_files.values():
            try:
                os.remove(path)
            except OSError:
                pass
        try:
            os.rmdir(self._temp_dir)
        except OSError:
            pass

    def _toggle_on_top(self):
        self.root.attributes("-topmost", self._on_top.get())

    def run(self):
        self.root.mainloop()


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    SoundTesterApp().run()
