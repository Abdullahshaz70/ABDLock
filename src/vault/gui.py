"""ABDLock desktop app. Same engine as the CLI (vault.core); heavy work runs on a thread.
Animation is hand-rolled on Tk's after() loop: no extra dependencies, so the one-file .exe stays small."""
import math
import os
import random
import string
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from vault.core import VaultError, add, change_password, lock, unlock

BG, PANEL, CARD, EDGE = "#07090D", "#0B0F15", "#121922", "#1F2A3A"
ACCENT, ACCENT_HI, VIOLET = "#22D3AA", "#5EEAD4", "#8B5CF6"
TEXT, MUTED, DANGER, WARN = "#E6EDF3", "#7D8B9C", "#F43F5E", "#F59E0B"
GLYPHS = string.ascii_letters + string.digits + "#$%&*+<>/\\"


# ---------- animation primitives ----------

def mix(a: str, b: str, t: float) -> str:
    """Blend two #rrggbb colours, t=0 -> a, t=1 -> b."""
    x, y = int(a[1:], 16), int(b[1:], 16)
    return "#" + "".join(f"{round(((x >> s) & 255) * (1 - t) + ((y >> s) & 255) * t):02x}" for s in (16, 8, 0))


def animate(w, ms, step, done=None, ease=lambda t: 1 - (1 - t) ** 3):
    """Call step(eased 0..1) every frame for ms milliseconds; stops quietly if w is destroyed."""
    start = time.perf_counter()

    def tick():
        if not w.winfo_exists():
            return
        t = min(1.0, (time.perf_counter() - start) * 1000 / ms)
        step(ease(t))
        if t < 1:
            w.after(16, tick)
        elif done:
            done()

    tick()


def scramble(label, text, ms=450, delay=0):
    """'Decrypt' effect: random glyphs that settle into text left to right."""
    def run():
        animate(label, ms, lambda e: label.configure(text="".join(
            c if i < e * len(text) or c == " " else random.choice(GLYPHS) for i, c in enumerate(text))),
                ease=lambda t: t)
    label.after(delay, run) if delay else run()


def pulse(w, a, b, period=2.0):
    def tick():
        if w.winfo_exists():
            w.configure(text_color=mix(a, b, (math.sin(time.perf_counter() * 2 * math.pi / period) + 1) / 2))
            w.after(50, tick)
    tick()


def rrect(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


# ---------- helpers kept from v1 ----------

def usb_root() -> Path | None:
    """The removable drive this app runs from, if any (Windows only)."""
    if os.name != "nt":
        return None
    import ctypes
    here = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve()
    drive = here.drive + "\\"
    return Path(drive) if ctypes.windll.kernel32.GetDriveTypeW(drive) == 2 else None  # 2 = DRIVE_REMOVABLE


def find_vaults(root: Path) -> list[Path]:
    # shortcut: only scans 2 levels deep, upgrade to a background rglob if people nest vaults deeper
    return sorted({*root.glob("*.abd"), *root.glob("*/*.abd")})[:12]


def strength(pw: str) -> tuple[float, str, str]:
    kinds = sum(any(f(c) for c in pw) for f in (str.islower, str.isupper, str.isdigit, lambda c: not c.isalnum()))
    score = (len(pw) >= 8) + (len(pw) >= 12) + (len(pw) >= 16) + (kinds >= 3)
    if len(pw) < 8:
        return len(pw) / 32, "Too short (min 8)", DANGER
    return [(0.3, "Weak", DANGER), (0.5, "Okay", WARN), (0.75, "Strong", ACCENT), (1.0, "Excellent", ACCENT_HI)][score - 1]


def font(size, weight="normal"):
    return ctk.CTkFont(family="Segoe UI", size=size, weight=weight)


# ---------- widgets ----------

class Orb(tk.Canvas):
    """Animated padlock hero. States: idle (slow orbit), busy (fast orbit + progress ring),
    ok (bright, shackle moves to lift_ok), err (red + shake)."""
    S = 150

    def __init__(self, master, lift=0.0):
        super().__init__(master, width=self.S, height=self.S, bg=BG, highlightthickness=0)
        self.state, self.progress, self.frame, self.ang, self.shake = "idle", 0.0, 0, 0.0, 0.0
        self.col, self.lift, self.lift_to = ACCENT, lift, lift
        self._job = None
        self._tick()

    def set(self, state, lift=None):
        self.state = state
        if lift is not None:
            self.lift_to = lift
        if state == "err":
            self.shake = 1.0

    def destroy(self):
        if self._job:
            self.after_cancel(self._job)
        super().destroy()

    def _tick(self):
        self.frame += 1
        target = {"idle": ACCENT, "busy": VIOLET, "ok": ACCENT_HI, "err": DANGER}[self.state]
        self.col = mix(self.col, target, 0.12)
        self.lift += (self.lift_to - self.lift) * 0.18
        self.ang += 7 if self.state == "busy" else 1.1
        self.shake *= 0.9
        self._draw()
        self._job = self.after(33, self._tick)

    def _draw(self):
        self.delete("all")
        cy = self.S / 2
        c = cy + math.sin(self.frame * 1.9) * 9 * self.shake
        glow = (math.sin(self.frame / 11) + 1) / 2
        for i, r in enumerate((52, 44, 37)):
            r += 3 * glow
            self.create_oval(c - r, cy - r, c + r, cy + r, fill=mix(BG, self.col, 0.05 + 0.05 * i), outline="")
        for r, ext, speed, w in ((70, 70, 1.0, 2), (62, 110, -1.6, 3)):
            for k in (0, 180):
                self.create_arc(c - r, cy - r, c + r, cy + r, start=self.ang * speed + k, extent=ext,
                                style="arc", outline=mix(BG, self.col, 0.75), width=w)
        if self.state == "busy" and self.progress > 0.002:
            self.create_arc(c - 74, cy - 74, c + 74, cy + 74, start=90, extent=-359.9 * self.progress,
                            style="arc", outline=ACCENT_HI, width=3)
        top = cy - 12 - self.lift
        self.create_arc(c - 14, top - 14, c + 14, top + 14, start=0, extent=180, style="arc", outline=self.col, width=6)
        self.create_line(c - 14, top, c - 14, cy - 2, fill=self.col, width=6)
        self.create_line(c + 14, top, c + 14, top + 10, fill=self.col, width=6)
        rrect(self, c - 23, cy - 4, c + 23, cy + 28, 8, fill=self.col, outline="")
        self.create_oval(c - 4, cy + 6, c + 4, cy + 14, fill=BG, outline="")
        self.create_line(c, cy + 12, c, cy + 20, fill=BG, width=3)


class Field(ctk.CTkFrame):
    """Labelled entry with animated focus ring; secret=True adds a show/hide toggle."""

    def __init__(self, master, label, secret=False, **kw):
        super().__init__(master, fg_color="transparent")
        self.label = ctk.CTkLabel(self, text=label.upper(), font=font(11, "bold"), text_color=MUTED)
        self.label.pack(anchor="w")
        self.row = row = ctk.CTkFrame(self, fg_color=CARD, corner_radius=12, border_width=1, border_color=EDGE)
        row.pack(fill="x", pady=(4, 0))
        self.entry = ctk.CTkEntry(row, show="•" if secret else "", height=42, border_width=0, fg_color=CARD,
                                  font=font(14), text_color=TEXT, **kw)
        self.entry.pack(side="left", fill="x", expand=True, padx=(12, 4))
        if secret:
            self.eye = ctk.CTkButton(row, text="show", width=52, height=30, fg_color="transparent", hover_color=EDGE,
                                     text_color=MUTED, font=font(12), command=self._toggle)
            self.eye.pack(side="right", padx=6)
        self.entry.bind("<FocusIn>", lambda e: self._ring(EDGE, ACCENT), add="+")
        self.entry.bind("<FocusOut>", lambda e: self._ring(ACCENT, EDGE), add="+")

    def _ring(self, a, b):
        animate(self.row, 220, lambda e: self.row.configure(border_color=mix(a, b, e)))

    def _toggle(self):
        hidden = self.entry.cget("show") == "•"
        self.entry.configure(show="" if hidden else "•")
        self.eye.configure(text="hide" if hidden else "show")

    def get(self):
        return self.entry.get()

    def clear(self):
        self.entry.delete(0, "end")


class PathPicker(ctk.CTkFrame):
    """Target card: shows the chosen path, with buttons to choose it."""

    def __init__(self, master, title, buttons):
        super().__init__(master, fg_color=CARD, corner_radius=16, border_width=1, border_color=EDGE)
        self.path: Path | None = None
        self.icon = ctk.CTkLabel(self, text="◇", font=font(30), text_color=VIOLET)
        self.icon.pack(pady=(14, 0))
        self.label = ctk.CTkLabel(self, text=title, font=font(15, "bold"), text_color=TEXT, wraplength=440)
        self.label.pack(pady=(0, 2), padx=16)
        self.sub = ctk.CTkLabel(self, text="Nothing selected", font=font(12), text_color=MUTED, wraplength=440)
        self.sub.pack(padx=16)
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(pady=(10, 14))
        for text, picker in buttons:
            ctk.CTkButton(bar, text=text, height=34, corner_radius=17, fg_color=EDGE, hover_color="#2B3A50",
                          text_color=TEXT, font=font(13), command=lambda p=picker: self.set(p())).pack(side="left", padx=4)

    def set(self, value):
        if not value:
            return
        self.path = Path(value)
        self.icon.configure(text="◆", text_color=ACCENT)
        scramble(self.label, self.path.name, 380)
        self.sub.configure(text=str(self.path.parent))
        animate(self, 400, lambda e: self.configure(border_color=mix(EDGE, ACCENT, e)))


class Page(ctk.CTkScrollableFrame):
    lift_idle, lift_ok = 0.0, 0.0  # padlock shackle height before / after success

    def __init__(self, app, title, subtitle):
        super().__init__(app.main, fg_color=BG, scrollbar_button_color=PANEL, scrollbar_button_hover_color=EDGE)
        self.app = app
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=36, pady=(22, 10))
        self.orb = Orb(head, self.lift_idle)
        self.orb.pack(side="right")
        text = ctk.CTkFrame(head, fg_color="transparent")
        text.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(text, text="", height=20).pack()
        self.title_lbl = ctk.CTkLabel(text, text="", font=font(30, "bold"), text_color=TEXT, anchor="w")
        self.title_lbl.pack(anchor="w")
        ctk.CTkLabel(text, text=subtitle, font=font(13), text_color=MUTED, anchor="w", justify="left",
                     wraplength=420).pack(anchor="w", pady=(2, 0))
        scramble(self.title_lbl, title, 500)

    def add(self, widget, pady=(0, 16)):
        widget.pack(fill="x", padx=36, pady=pady)
        return widget

    def action(self, text, command):
        self.btn = self.add(ctk.CTkButton(self, text=text, height=50, corner_radius=14, fg_color=ACCENT,
                                          hover_color=ACCENT_HI, text_color="#04120E", font=font(15, "bold"),
                                          text_color_disabled="#04120E", command=command), pady=(8, 10))
        self.btn_text = text
        return self.btn

    def status_row(self):
        row = self.add(ctk.CTkFrame(self, fg_color="transparent"), pady=(0, 6))
        self.bar = ctk.CTkProgressBar(row, height=6, corner_radius=3, fg_color=CARD, progress_color=ACCENT)
        self.bar.set(0)
        self.bar.pack(side="left", fill="x", expand=True, pady=6)
        self.pct = ctk.CTkLabel(row, text="", width=44, font=font(11, "bold"), text_color=MUTED, anchor="e")
        self.pct.pack(side="right")
        self.status = ctk.CTkLabel(self, text="", font=font(13), text_color=MUTED, wraplength=520, justify="left", anchor="w")
        self.add(self.status)

    def say(self, text, color=MUTED):
        self.status.configure(text=text, text_color=color)

    def fail(self, text):
        self.say(text, DANGER)
        self.orb.set("err")
        self.orb.after(1400, lambda: self.orb.set("idle"))


class LockPage(Page):
    lift_idle, lift_ok = 12.0, 0.0  # open padlock snaps shut

    def __init__(self, app):
        super().__init__(app, "Lock", "Turn a folder or file into one encrypted .abd vault.")
        self.target = self.add(PathPicker(self, "Choose what to lock", [
            ("Folder", filedialog.askdirectory), ("File", filedialog.askopenfilename)]))
        self.pw = self.add(Field(self, "Password", secret=True), pady=(0, 6))
        self.meter = self.add(ctk.CTkProgressBar(self, height=4, fg_color=CARD, progress_color=MUTED), pady=(0, 2))
        self.meter.set(0)
        self.meter_label = self.add(ctk.CTkLabel(self, text=" ", font=font(11), text_color=MUTED, anchor="w"), pady=(0, 10))
        self.pw.entry.bind("<KeyRelease>", self._rate)
        self.pw2 = self.add(Field(self, "Repeat password", secret=True))
        self.action("Lock it  →", self.go)
        self.status_row()

    def _rate(self, _=None):
        value, label, color = strength(self.pw.get())
        start, old = self.meter.get(), self.meter.cget("progress_color")
        animate(self.meter, 260, lambda e: self.meter.configure(progress_color=mix(old, color, e)) or
                self.meter.set(start + (value - start) * e))
        self.meter_label.configure(text=label, text_color=color)

    def go(self):
        src, pw = self.target.path, self.pw.get()
        if not src:
            return self.fail("Choose a folder or file first.")
        if len(pw) < 8:
            return self.fail("Password must be at least 8 characters.")
        if pw != self.pw2.get():
            return self.fail("Passwords don't match.")
        dest = src.with_name(src.name + ".abd")
        self.say("Encrypting…")
        self.app.run(self, lambda p: lock(src, dest, pw, p), lambda code: self._done(dest, code))

    def _done(self, dest, code):
        self.pw.clear()
        self.pw2.clear()
        self.say(f"Locked → {dest}\nThe original is untouched: delete it once you've checked the vault unlocks.", ACCENT)
        self.app.toast("Vault sealed. Now save your recovery words.")
        self.after(1100, lambda: self.app.show_recovery(code))  # let the padlock snap shut first


class UnlockPage(Page):
    lift_idle, lift_ok = 0.0, 14.0  # closed padlock springs open

    def __init__(self, app):
        super().__init__(app, "Unlock", "Open a vault with your password, or your recovery words.")
        self.target = self.add(PathPicker(self, "Choose a vault", [
            ("Vault file", lambda: filedialog.askopenfilename(filetypes=[("ABDLock vault", "*.abd")]))]))
        if app.usb:
            vaults = find_vaults(app.usb)
            if vaults:
                self.add(ctk.CTkLabel(self, text="ON THIS USB", font=font(11, "bold"), text_color=MUTED, anchor="w"), pady=(0, 4))
                chips = self.add(ctk.CTkFrame(self, fg_color="transparent"))
                for v in vaults:
                    ctk.CTkButton(chips, text=v.stem, height=30, corner_radius=15, fg_color=PANEL, hover_color=EDGE,
                                  border_width=1, border_color=EDGE, text_color=TEXT, font=font(12),
                                  command=lambda v=v: self.target.set(v)).pack(side="left", padx=(0, 6))
        self.mode = ctk.StringVar(value="Password")
        self.add(ctk.CTkSegmentedButton(self, values=["Password", "Recovery words"], variable=self.mode, height=34,
                                        selected_color=EDGE, selected_hover_color=EDGE, unselected_color=PANEL,
                                        fg_color=PANEL, font=font(13), command=self._swap), pady=(0, 12))
        self.secret = self.add(Field(self, "Password", secret=True))
        self.action("Unlock  →", self.go)
        self.status_row()
        self.open_btn = ctk.CTkButton(self, text="Open folder  ↗", height=38, corner_radius=12, fg_color=EDGE,
                                      hover_color="#2B3A50", font=font(13))

    def _swap(self, mode):
        self.secret.clear()
        scramble(self.secret.label, "PASSWORD" if mode == "Password" else "RECOVERY WORDS (8, ANY SPACING)", 300)

    def go(self):
        vault, s = self.target.path, self.secret.get()
        if not vault:
            return self.fail("Choose a vault first.")
        if not s:
            return self.fail("Enter your password or recovery words.")
        out = vault.parent
        kw = {"password": s} if self.mode.get() == "Password" else {"code": s}
        self.say("Checking key and decrypting…")
        self.app.run(self, lambda p: unlock(vault, out, on_progress=p, **kw), lambda _: self._done(out))

    def _done(self, out):
        self.secret.clear()
        self.say(f"Unlocked into {out}", ACCENT)
        self.app.toast("Vault opened.")
        if os.name == "nt":
            self.open_btn.configure(command=lambda: os.startfile(out))
            self.open_btn.pack(anchor="w", padx=36, pady=(0, 20))


class AddPage(Page):
    def __init__(self, app):
        super().__init__(app, "Add", "Put more into an existing vault. Only the new data is encrypted.")
        self.target = self.add(PathPicker(self, "Choose a vault", [
            ("Vault file", lambda: filedialog.askopenfilename(filetypes=[("ABDLock vault", "*.abd")]))]))
        self.source = self.add(PathPicker(self, "Choose what to add", [
            ("Folder", filedialog.askdirectory), ("File", filedialog.askopenfilename)]))
        self.mode = ctk.StringVar(value="Password")
        self.add(ctk.CTkSegmentedButton(self, values=["Password", "Recovery words"], variable=self.mode, height=34,
                                        selected_color=EDGE, selected_hover_color=EDGE, unselected_color=PANEL,
                                        fg_color=PANEL, font=font(13)), pady=(0, 12))
        self.secret = self.add(Field(self, "Password or recovery words", secret=True))
        self.action("Add to vault  →", self.go)
        self.status_row()

    def go(self):
        vault, src, s = self.target.path, self.source.path, self.secret.get()
        if not vault or not src:
            return self.fail("Choose a vault and something to add.")
        if not s:
            return self.fail("Enter your password or recovery words.")
        kw = {"password": s} if self.mode.get() == "Password" else {"code": s}
        self.say("Encrypting the new data…")
        self.app.run(self, lambda p: add(src, vault, on_progress=p, **kw), lambda _: self._done(vault))

    def _done(self, vault):
        self.secret.clear()
        self.say(f"Added to {vault}\nThe original is untouched: delete it once you've checked the vault unlocks.", ACCENT)
        self.app.toast("Added to vault.")


class PasswordPage(Page):
    def __init__(self, app):
        super().__init__(app, "Password", "Change it, or set a new one with your recovery words. Instant: data is not re-encrypted.")
        self.target = self.add(PathPicker(self, "Choose a vault", [
            ("Vault file", lambda: filedialog.askopenfilename(filetypes=[("ABDLock vault", "*.abd")]))]))
        self.mode = ctk.StringVar(value="Current password")
        self.add(ctk.CTkSegmentedButton(self, values=["Current password", "Recovery words"], variable=self.mode,
                                        height=34, selected_color=EDGE, selected_hover_color=EDGE,
                                        unselected_color=PANEL, fg_color=PANEL, font=font(13)), pady=(0, 12))
        self.old = self.add(Field(self, "Current password or recovery words", secret=True))
        self.new = self.add(Field(self, "New password", secret=True))
        self.new2 = self.add(Field(self, "Repeat new password", secret=True))
        self.action("Change password  →", self.go)
        self.status_row()

    def go(self):
        vault, old, new = self.target.path, self.old.get(), self.new.get()
        if not vault or not old:
            return self.fail("Choose a vault and enter the current password or recovery words.")
        if len(new) < 8 or new != self.new2.get():
            return self.fail("New password must be 8+ characters and match.")
        kw = {"password": old} if self.mode.get() == "Current password" else {"code": old}
        self.say("Re-keying…")
        self.app.run(self, lambda p: change_password(vault, new, **kw), lambda _: self._done())

    def _done(self):
        for f in (self.old, self.new, self.new2):
            f.clear()
        self.say("Password changed. Your recovery words still work.", ACCENT)
        self.app.toast("Password changed.")


class RecoveryPage(ctk.CTkFrame):
    """Shows the 8 words once (decrypting in one by one), then quizzes two of them."""

    def __init__(self, app, code):
        super().__init__(app.main, fg_color=BG)
        self.app, self.words = app, code.split()
        title = ctk.CTkLabel(self, text="", font=font(30, "bold"), text_color=TEXT)
        title.pack(anchor="w", padx=36, pady=(34, 0))
        scramble(title, "Your recovery words", 500)
        ctk.CTkLabel(self, text="Shown once. Memorize them — don't save them anywhere. They're the only way back if you forget\n"
                                "your password. Nobody, including this tool, can recover them for you.",
                     font=font(13), text_color=WARN, justify="left").pack(anchor="w", padx=36, pady=(4, 22))
        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(padx=36, anchor="w")
        for i, w in enumerate(self.words):
            chip = ctk.CTkFrame(grid, fg_color=CARD, corner_radius=12, border_width=1, border_color=EDGE)
            chip.grid(row=i // 4, column=i % 4, padx=(0, 10), pady=(0, 10), sticky="ew")
            ctk.CTkLabel(chip, text=f"{i + 1:02}", font=font(11), text_color=VIOLET).pack(side="left", padx=(10, 4), pady=12)
            word = ctk.CTkLabel(chip, text="", font=ctk.CTkFont(family="Consolas", size=15, weight="bold"),
                                text_color=TEXT, width=96, anchor="w")
            word.pack(side="left", padx=(0, 10))
            scramble(word, w, 500, delay=300 + i * 120)
            chip.after(300 + i * 120, lambda c=chip: animate(c, 700, lambda e, c=c: c.configure(
                border_color=mix(ACCENT, EDGE, e))))
        self.grid_frame = grid
        self.btn = ctk.CTkButton(self, text="I've memorized them  →", height=50, corner_radius=14, fg_color=ACCENT,
                                 hover_color=ACCENT_HI, text_color="#04120E", font=font(15, "bold"), command=self.quiz)
        self.btn.pack(fill="x", padx=36, pady=(22, 0))

    def quiz(self):
        self.grid_frame.destroy()
        self.btn.destroy()
        self.ask = sorted(random.sample(range(8), 2))
        self.fields = [Field(self, f"Word #{i + 1}") for i in self.ask]
        for f in self.fields:
            f.pack(fill="x", padx=36, pady=(0, 12))
        self.fields[0].entry.focus_set()
        self.msg = ctk.CTkLabel(self, text="", font=font(13), text_color=DANGER)
        self.msg.pack(anchor="w", padx=36)
        ctk.CTkButton(self, text="Check", height=50, corner_radius=14, fg_color=ACCENT, hover_color=ACCENT_HI,
                      text_color="#04120E", font=font(15, "bold"), command=self.check).pack(fill="x", padx=36, pady=8)
        ctk.CTkButton(self, text="Show the words again", fg_color="transparent", hover_color=PANEL, text_color=MUTED,
                      font=font(12), command=lambda: self.app.show_recovery(" ".join(self.words))).pack(anchor="w", padx=30)

    def check(self):
        if all(f.get().strip().lower() == self.words[i] for f, i in zip(self.fields, self.ask)):
            self.words = []
            self.app.toast("Recovery words confirmed.")
            self.app.nav("Lock")
        else:
            self.msg.configure(text="Not quite. Try again, or look at the words once more.")
            animate(self, 400, lambda e: self.place_configure(x=round(math.sin(e * 25) * 10 * (1 - e))))


class App(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=BG)
        ctk.set_appearance_mode("dark")
        self.title("ABDLock")
        self.geometry("940x680")
        self.minsize(860, 600)
        self.attributes("-alpha", 0.0)
        self.usb = usb_root()
        self.busy, self.page, self._toast = False, None, None

        side = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0, width=220)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        brand = ctk.CTkFrame(side, fg_color="transparent")
        brand.pack(anchor="w", padx=22, pady=(28, 2))
        gem = ctk.CTkLabel(brand, text="◆", font=font(22, "bold"))
        gem.pack(side="left")
        pulse(gem, ACCENT, VIOLET, 3.0)
        ctk.CTkLabel(brand, text=" ABDLock", font=font(21, "bold"), text_color=TEXT).pack(side="left")
        ctk.CTkLabel(side, text="zero-knowledge vaults", font=font(11), text_color=MUTED).pack(anchor="w", padx=24, pady=(0, 28))
        self.tabs = {}
        for name, icon in (("Lock", "⬢"), ("Add", "✚"), ("Unlock", "⬡"), ("Password", "✦")):
            self.tabs[name] = ctk.CTkButton(side, text=f"   {icon}   {name}", anchor="w", height=44, corner_radius=10,
                                            fg_color="transparent", hover_color=CARD, text_color=MUTED,
                                            font=font(14), command=lambda n=name: self.nav(n))
            self.tabs[name].pack(fill="x", padx=12, pady=3)
        self.indicator = tk.Frame(side, bg=ACCENT, width=4, height=24)
        self._ind_y = None

        foot = ctk.CTkFrame(side, fg_color=CARD, corner_radius=12)
        foot.pack(side="bottom", fill="x", padx=14, pady=18)
        dot = ctk.CTkLabel(foot, text="●", font=font(12))
        dot.pack(side="left", padx=(12, 4), pady=6)
        pulse(dot, ACCENT if self.usb else MUTED, BG, 1.6)
        ctk.CTkLabel(foot, text=f"USB  {self.usb}" if self.usb else "Local disk", font=font(12, "bold"),
                     text_color=TEXT).pack(side="left")
        ctk.CTkLabel(side, text="AES-256-GCM · Argon2id", font=font(10), text_color=MUTED).pack(side="bottom")

        self.main = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.main.pack(side="left", fill="both", expand=True)
        self.nav("Unlock" if self.usb else "Lock")
        self.after(60, lambda: animate(self, 450, lambda e: self.attributes("-alpha", e)))

    def _swap(self, page):
        if self.page:
            self.page.destroy()  # pages hold typed secrets: don't keep them around
        self.page = page
        animate(page, 320, lambda e: page.place(relx=0.05 * (1 - e), rely=0, relwidth=1, relheight=1))

    def _move_indicator(self, tab):
        if tab is None:
            return self.indicator.place_forget()
        self.update_idletasks()
        to = tab.winfo_y() + (tab.winfo_height() - 24) // 2
        start = self._ind_y if self._ind_y is not None else to
        self._ind_y = to
        animate(self.indicator, 300, lambda e: self.indicator.place(x=4, y=round(start + (to - start) * e)))

    def nav(self, name):
        if self.busy:
            return
        for n, b in self.tabs.items():
            b.configure(fg_color=CARD if n == name else "transparent", text_color=TEXT if n == name else MUTED)
        self._move_indicator(self.tabs[name])
        self._swap({"Lock": LockPage, "Add": AddPage, "Unlock": UnlockPage, "Password": PasswordPage}[name](self))

    def show_recovery(self, code):
        for b in self.tabs.values():
            b.configure(fg_color="transparent", text_color=MUTED)
        self._move_indicator(None)
        self._swap(RecoveryPage(self, code))

    def toast(self, text, color=ACCENT):
        if self._toast:
            self._toast.destroy()
        t = self._toast = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14, border_width=1, border_color=color)
        ctk.CTkLabel(t, text="●", text_color=color, font=font(12)).pack(side="left", padx=(14, 6), pady=12)
        ctk.CTkLabel(t, text=text, text_color=TEXT, font=font(13), wraplength=320, justify="left").pack(side="left", padx=(0, 16))
        place = lambda y: t.place(relx=0.98, rely=1.0, anchor="se", y=round(y))
        animate(t, 380, lambda e: place(80 - 100 * e))
        t.after(3400, lambda: t.winfo_exists() and animate(t, 260, lambda e: place(-20 + 100 * e), t.destroy,
                                                           ease=lambda x: x * x))

    def run(self, page, work, done):
        """Run work(progress_cb) on a thread; marshal progress and result back to the Tk thread."""
        if self.busy:
            return
        self.busy, state, shown = True, {"p": 0.0}, [0.0]
        page.orb.set("busy")
        page.btn.configure(state="disabled", text="Working…")

        def worker():
            try:
                state["ok"] = work(lambda f: state.__setitem__("p", f))
            except VaultError as e:
                state["err"] = str(e)
            except OSError as e:
                state["err"] = f"File error: {e}"

        t = threading.Thread(target=worker, daemon=True)
        t.start()

        def poll():
            if not page.winfo_exists():
                self.busy = False
                return
            shown[0] += (state["p"] - shown[0]) * 0.3  # ease toward the real progress
            page.bar.set(shown[0])
            page.orb.progress = shown[0]
            page.pct.configure(text=f"{shown[0] * 100:.0f}%")
            if t.is_alive():
                return self.after(30, poll)
            self.busy = False
            page.btn.configure(state="normal", text=page.btn_text)
            if "err" in state:
                page.bar.set(0)
                page.pct.configure(text="")
                page.fail(state["err"])
                self.toast(state["err"], DANGER)
            else:
                page.bar.set(1)
                page.pct.configure(text="100%")
                page.orb.set("ok", page.lift_ok)
                done(state.get("ok"))

        poll()


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
