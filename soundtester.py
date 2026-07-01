"""
Sound Tester v2 - Test your volume with rich, satisfying sounds.
All sounds are synthesized from scratch. No external audio files.
"""

import tkinter as tk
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
import random

# Crisp rendering on high-DPI displays
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


# ---------------------------------------------------------------------------
#  Synthesis engine (v2)
# ---------------------------------------------------------------------------

RATE = 44100
TWO_PI = 2.0 * math.pi

# Seeded RNG so noise textures are consistent across launches
_rng = random.Random(42)


def _to_wav(samples):
    """Convert float samples to in-memory WAV bytes."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        clamped = [int(max(-1.0, min(1.0, s)) * 32767) for s in samples]
        wf.writeframes(struct.pack(f"<{len(clamped)}h", *clamped))
    return buf.getvalue()


def _reverb(samples, taps=None, room=1.0):
    """Multi-tap reverb with high-frequency damping per echo.

    taps: list of (delay_ms, amplitude) pairs
    room: overall size multiplier (scales delays)
    """
    if taps is None:
        taps = [(23, 0.35), (41, 0.25), (59, 0.18), (79, 0.12), (103, 0.07)]

    max_delay = int(RATE * max(t[0] for t in taps) * room / 1000)
    out = list(samples) + [0.0] * max_delay

    for delay_ms, amp in taps:
        d = int(RATE * delay_ms * room / 1000)
        # Each echo: add with damping (simple 2-sample averaging for HF roll-off)
        prev = 0.0
        for i in range(len(samples)):
            damped = 0.7 * samples[i] + 0.3 * prev
            prev = samples[i]
            out[i + d] += damped * amp

    peak = max(abs(x) for x in out) or 1.0
    return [x / peak * 0.9 for x in out]


def _soft_clip(samples, threshold=0.85):
    """Gentle saturation to prevent harsh digital clipping."""
    out = []
    for s in samples:
        if abs(s) < threshold:
            out.append(s)
        else:
            sign = 1.0 if s >= 0 else -1.0
            excess = (abs(s) - threshold) / (1.0 - threshold)
            out.append(sign * (threshold + (1.0 - threshold) * math.tanh(excess * 2)))
    return out


def _mix(*layers):
    """Mix multiple sample lists together, zero-padding shorter ones."""
    length = max(len(layer) for layer in layers)
    out = [0.0] * length
    for layer in layers:
        for i, s in enumerate(layer):
            out[i] += s
    return out


def _noise_samples(n):
    """Generate n samples of white noise."""
    return [_rng.uniform(-1, 1) for _ in range(n)]


# ---------------------------------------------------------------------------
#  Sound generators
# ---------------------------------------------------------------------------

def make_glass_tap():
    """Clean, bright glass tap — like tapping a crystal wine glass."""
    n = int(RATE * 0.5)
    out = [0.0] * n

    # Two tones at a perfect fifth: bright and pleasant
    freqs = [(2200, 1.0), (3300, 0.6), (4400, 0.15)]
    for freq, amp in freqs:
        for i in range(n):
            t = i / RATE
            out[i] += amp * math.sin(TWO_PI * freq * t) * math.exp(-t * 12)

    # Tiny noise transient at onset (first 2ms) for the "tap"
    tap_n = int(RATE * 0.002)
    noise = _noise_samples(tap_n)
    for i in range(tap_n):
        out[i] += noise[i] * 0.3 * (1.0 - i / tap_n)

    peak = max(abs(x) for x in out) or 1.0
    out = [x / peak * 0.45 for x in out]
    return _to_wav(_reverb(out, room=0.6))


def make_bamboo():
    """Warm, woody bamboo knock — cozy and tactile."""
    n = int(RATE * 0.4)
    out = [0.0] * n

    # Woody fundamental with strong odd harmonics
    fundamental = 380
    for harmonic, amp in [(1, 1.0), (2, 0.4), (3, 0.6), (5, 0.2), (7, 0.08)]:
        decay_rate = 8 + harmonic * 3  # higher harmonics decay faster
        for i in range(n):
            t = i / RATE
            out[i] += amp * math.sin(TWO_PI * fundamental * harmonic * t) * math.exp(-t * decay_rate)

    # Noise burst for the "knock" texture (first 4ms)
    burst_n = int(RATE * 0.004)
    noise = _noise_samples(burst_n)
    for i in range(burst_n):
        fade = 1.0 - (i / burst_n) ** 0.5
        out[i] += noise[i] * 0.5 * fade

    peak = max(abs(x) for x in out) or 1.0
    out = [x / peak * 0.5 for x in out]
    return _to_wav(_reverb(out, room=0.5))


def make_singing_bowl():
    """Rich, evolving singing bowl with beating frequencies."""
    dur = 2.8
    n = int(RATE * dur)
    out = [0.0] * n

    # Pairs of close frequencies create "beating" — the wavering sound
    pairs = [
        (528, 530, 1.0),     # ~2 Hz beat — slow, gentle wavering
        (1056, 1060, 0.5),   # ~4 Hz beat at octave
        (1584, 1590, 0.2),   # ~6 Hz beat at 3rd harmonic
    ]

    for f1, f2, amp in pairs:
        for i in range(n):
            t = i / RATE
            env = math.exp(-t * 1.2) * amp
            # Quick attack (5ms)
            if t < 0.005:
                env *= t / 0.005
            out[i] += env * (math.sin(TWO_PI * f1 * t) + math.sin(TWO_PI * f2 * t))

    peak = max(abs(x) for x in out) or 1.0
    out = [x / peak * 0.4 for x in out]
    return _to_wav(_reverb(out, taps=[(31, 0.3), (53, 0.22), (79, 0.15), (113, 0.1), (151, 0.06)], room=1.3))


def make_dewdrop():
    """Refined water droplet with a secondary bounce."""
    # Primary drop
    dur1 = 0.2
    n1 = int(RATE * dur1)
    drop1 = [0.0] * n1
    phase = 0.0
    for i in range(n1):
        t = i / RATE
        # Exponential frequency sweep
        freq = 2200 * math.exp(-t * 8) + 500
        phase += TWO_PI * freq / RATE
        drop1[i] = math.sin(phase) * 0.5 * math.exp(-t * 15)

    # Secondary smaller bounce, 80ms later
    gap = int(RATE * 0.08)
    dur2 = 0.12
    n2 = int(RATE * dur2)
    bounce = [0.0] * n2
    phase = 0.0
    for i in range(n2):
        t = i / RATE
        freq = 2800 * math.exp(-t * 12) + 700
        phase += TWO_PI * freq / RATE
        bounce[i] = math.sin(phase) * 0.25 * math.exp(-t * 20)

    # Combine with gap
    total = drop1 + [0.0] * gap + bounce
    return _to_wav(_reverb(total, room=0.8))


def make_fm_bell():
    """Metallic, shimmering bell using FM synthesis."""
    dur = 1.2
    n = int(RATE * dur)
    out = [0.0] * n

    carrier = 620
    # Inharmonic ratio gives bell-like quality
    mod_freq = carrier * 1.414

    for i in range(n):
        t = i / RATE
        # Modulation index decays: bright attack -> warm tail
        mod_index = 4.0 * math.exp(-t * 5) + 0.3
        modulator = mod_index * math.sin(TWO_PI * mod_freq * t)
        val = math.sin(TWO_PI * carrier * t + modulator)

        # Envelope: quick attack, long exponential decay
        env = math.exp(-t * 2.5)
        if t < 0.003:
            env *= t / 0.003

        out[i] = val * env * 0.4

    return _to_wav(_reverb(out, room=1.0))


def make_rising_chime():
    """Two-note ascending chime — modern notification feel."""
    # Note 1: C6 (1047 Hz)
    dur1 = 0.14
    n1 = int(RATE * dur1)
    note1 = [0.0] * n1
    for i in range(n1):
        t = i / RATE
        env = 1.0
        if t < 0.008:
            env = t / 0.008
        if t > dur1 - 0.04:
            env *= (dur1 - t) / 0.04
        note1[i] = (math.sin(TWO_PI * 1047 * t)
                     + 0.2 * math.sin(TWO_PI * 2094 * t)) * env * 0.35

    # Short gap
    gap = int(RATE * 0.03)

    # Note 2: E6 (1318 Hz) — major third up, universally pleasant
    dur2 = 0.25
    n2 = int(RATE * dur2)
    note2 = [0.0] * n2
    for i in range(n2):
        t = i / RATE
        env = math.exp(-t * 4)
        if t < 0.008:
            env *= t / 0.008
        note2[i] = (math.sin(TWO_PI * 1318 * t)
                     + 0.2 * math.sin(TWO_PI * 2636 * t)) * env * 0.4

    total = note1 + [0.0] * gap + note2
    return _to_wav(_reverb(total, room=0.7))


def make_soft_ping():
    """Gentle, muted ping — intimate and close."""
    dur = 0.6
    n = int(RATE * dur)
    out = [0.0] * n

    freq = 660  # E5
    for i in range(n):
        t = i / RATE
        # Mostly fundamental, very weak harmonics — soft quality
        val = (math.sin(TWO_PI * freq * t)
               + 0.08 * math.sin(TWO_PI * freq * 2 * t)
               + 0.03 * math.sin(TWO_PI * freq * 3 * t))

        # Smooth attack (15ms), natural exponential decay
        env = math.exp(-t * 5)
        if t < 0.015:
            env *= t / 0.015

        out[i] = val * env * 0.4

    # Minimal reverb — keeps it sounding close and intimate
    return _to_wav(_reverb(out, taps=[(19, 0.15), (37, 0.08)], room=0.4))


def make_shimmer():
    """Ethereal, evolving sci-fi shimmer."""
    dur = 2.0
    n = int(RATE * dur)
    out = [0.0] * n

    # Stacked octaves with independent slow vibrato
    layers = [
        (400,  1.0, 3.1),   # (freq, amplitude, vibrato_rate)
        (800,  0.6, 4.3),
        (1600, 0.3, 5.7),
        (3200, 0.12, 7.1),
    ]

    for freq, amp, vib_rate in layers:
        for i in range(n):
            t = i / RATE
            # Slight vibrato gives life
            vibrato = 1.0 + 0.003 * math.sin(TWO_PI * vib_rate * t)
            val = math.sin(TWO_PI * freq * vibrato * t)

            # Slow swell in, long fade out
            if t < 0.3:
                env = (t / 0.3) ** 0.5  # concave attack for smooth swell
            elif t > dur - 0.8:
                env = ((dur - t) / 0.8) ** 1.5
            else:
                env = 1.0

            out[i] += val * env * amp * 0.2

    out = _soft_clip(out)
    return _to_wav(_reverb(out, taps=[(29, 0.3), (47, 0.25), (71, 0.2), (97, 0.15), (131, 0.1)], room=1.5))


# (display name, generator function)
SOUND_CATALOG = [
    ("Glass Tap",    make_glass_tap),
    ("Bamboo",       make_bamboo),
    ("Singing Bowl", make_singing_bowl),
    ("Dewdrop",      make_dewdrop),
    ("FM Bell",      make_fm_bell),
    ("Rising Chime", make_rising_chime),
    ("Soft Ping",    make_soft_ping),
    ("Shimmer",      make_shimmer),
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
        self._buttons = []
        self._temp_dir = tempfile.mkdtemp(prefix="soundtester_")
        atexit.register(self._cleanup_temp)
        self._build_ui()

        # Position window so the title bar is always grabbable
        self.root.update_idletasks()
        w = self.root.winfo_reqwidth()
        h = self.root.winfo_reqheight()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        # Keep at least 50px from top so the title bar is reachable
        y = max(50, y)
        self.root.geometry(f"+{x}+{y}")

        # Generate sounds in background
        threading.Thread(target=self._generate_all, daemon=True).start()

    def _build_ui(self):
        # Header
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

        # Buttons
        body = tk.Frame(self.root, bg=self.BG)
        body.pack(fill="both", expand=True, padx=14, pady=10)

        for idx, (name, _) in enumerate(SOUND_CATALOG):
            btn = tk.Button(
                body,
                text=f"  \u25B6   {name}",
                font=("Segoe UI", 10),
                bg=self.BTN_BG, fg=self.BTN_FG,
                activebackground=self.BTN_HOVER,
                activeforeground=self.BTN_FG,
                relief="solid", bd=1,
                anchor="w", cursor="hand2",
                pady=7, padx=4,
                state="disabled",
                command=lambda n=name: self._play(n),
            )
            btn.pack(fill="x", pady=2)
            btn.bind("<Enter>", lambda e, b=btn: b.configure(bg=self.BTN_HOVER))
            btn.bind("<Leave>", lambda e, b=btn: b.configure(bg=self.BTN_BG))

            # Keyboard shortcut: 1-8
            if idx < 9:
                self.root.bind(str(idx + 1), lambda e, n=name: self._play(n))

            self._buttons.append(btn)

        # Status
        self._status = tk.Label(
            body, text="Generating sounds\u2026",
            font=("Segoe UI", 8), fg="#aaaaaa", bg=self.BG,
        )
        self._status.pack(pady=(6, 0))

        # Always on top
        self._on_top = tk.BooleanVar(value=False)
        tk.Checkbutton(
            body, text="Always on top", variable=self._on_top,
            font=("Segoe UI", 9), bg=self.BG, fg="#555555",
            activebackground=self.BG, selectcolor="white",
            command=lambda: self.root.attributes("-topmost", self._on_top.get()),
        ).pack(pady=(4, 0))

    def _generate_all(self):
        for name, gen_fn in SOUND_CATALOG:
            wav_bytes = gen_fn()
            safe = name.replace(" ", "_").lower()
            path = os.path.join(self._temp_dir, f"{safe}.wav")
            with open(path, "wb") as f:
                f.write(wav_bytes)
            self._wav_files[name] = path
        self.root.after(0, self._on_ready)

    def _on_ready(self):
        for btn in self._buttons:
            btn.configure(state="normal")
        n = len(SOUND_CATALOG)
        self._status.configure(text=f"Press a button or key 1\u2013{n}")

    def _play(self, name):
        path = self._wav_files.get(name)
        if path:
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)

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

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    SoundTesterApp().run()
