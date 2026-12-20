from __future__ import annotations

import io
import math
import os
import random
import textwrap
import sys
import threading
import time
import urllib.request
from typing import Callable

# ════════════════════════════════════════════════════════════════
#  BRAILLE ANIMATION FRAMES  (dot-dot only)
# ════════════════════════════════════════════════════════════════

# braille dot bit layout: (left, right) per row
_BIT = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))

_BRAILLE = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
_DOTS = "⣾⣽⣻⢿⡿⣟⣯⣷"
_ASCII = "|/-\\"  # only used as non-tty fallback


def _pack(pix: set, width_cells: int) -> str:
    """Turn a set of (x, y) dot coords (x < 2*width, y < 4) into braille."""
    out = []
    for c in range(width_cells):
        bits = 0
        for dy in range(4):
            for dx in range(2):
                if (c * 2 + dx, dy) in pix:
                    bits |= _BIT[dy][dx]
        out.append(chr(0x2800 + bits))
    return "".join(out)


def _snake_frames(tail: int = 4) -> list[str]:
    path = [0x01, 0x02, 0x04, 0x40, 0x80, 0x20, 0x10, 0x08]
    return [chr(0x2800 + sum(path[(i - k) % 8] for k in range(tail)))
            for i in range(8)]


def _wave_frames(width: int = 8, n: int = 28, helix: bool = False) -> list[str]:
    frames = []
    for t in range(n):
        pix = set()
        shift = 2 * math.pi * t / n
        for x in range(width * 2):
            for ph in ((0, math.pi) if helix else (0,)):
                y = round((math.sin(x * 0.6 + shift + ph) + 1) / 2 * 3)
                pix.add((x, y))
        frames.append(_pack(pix, width))
    return frames


def _scan_frames(width: int = 8) -> list[str]:
    span = width * 2
    pos = list(range(span)) + list(range(span - 2, 0, -1))
    frames = []
    for i, head in enumerate(pos):
        direction = 1 if i < span else -1
        pix = set()
        for k in range(4):
            x = head - k * direction
            if 0 <= x < span:
                for y in range(4 - k):
                    pix.add((x, y))
        frames.append(_pack(pix, width))
    return frames


def _rain_frames(width: int = 8, n: int = 40) -> list[str]:
    rnd = random.Random(7)
    drops = [(rnd.randrange(n), rnd.randrange(1, 4)) for _ in range(width * 2)]
    frames = []
    for t in range(n):
        pix = set()
        for x, (off, speed) in enumerate(drops):
            y = ((t + off) * speed // 2) % 8
            if y < 4:
                pix.add((x, y))
            if 0 <= y - 1 < 4:
                pix.add((x, y - 1))
        frames.append(_pack(pix, width))
    return frames


def _fill_frames(width: int = 8) -> list[str]:
    """Dots fill up the bar column by column, then drain."""
    span = width * 2
    order = [(x, y) for x in range(span) for y in (3, 2, 1, 0)]
    frames = []
    for i in range(len(order) + 1):
        frames.append(_pack(set(order[:i]), width))
    for i in range(len(order), -1, -1):
        frames.append(_pack(set(order[:i]), width))
    return frames[::2]


def _pulse_frames(width: int = 8, n: int = 24) -> list[str]:
    """Dot density breathes in and out (dither pulse)."""
    span = width * 2
    bayer = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]
    frames = []
    for t in range(n):
        level = (math.sin(2 * math.pi * t / n - math.pi / 2) + 1) / 2 * 16
        pix = {(x, y) for x in range(span) for y in range(4)
               if bayer[y][x % 4] < level}
        frames.append(_pack(pix, width))
    return frames


_FRAMES = {
    "braille": list(_BRAILLE),
    "dots":    list(_DOTS),
    "snake":   _snake_frames(),
    "wave":    _wave_frames(),
    "helix":   _wave_frames(helix=True),
    "scan":    _scan_frames(),
    "rain":    _rain_frames(),
    "fill":    _fill_frames(),
    "pulse":   _pulse_frames(),
    "ascii":   list(_ASCII),
    "auto":    "auto",
}

_AUTO_SETS = ["dots"]
_IO_LOCK = threading.RLock()

_C = {
    "reset": "0", "bold": "1", "dim": "2", "italic": "3", "underline": "4",
    "red": "31", "green": "32", "yellow": "33", "blue": "34",
    "magenta": "35", "cyan": "36", "gray": "90",
    "bold_red": "1;31", "bold_green": "1;32", "bold_yellow": "1;33",
    "bold_blue": "1;34", "bold_magenta": "1;35", "bold_cyan": "1;36",
    "orange": "38;5;208", "pink": "38;5;204", "purple": "38;5;141",
    "teal": "38;5;30", "gold": "38;5;220", "violet": "38;5;99",
    "bold_orange": "1;38;5;208", "bold_pink": "1;38;5;204",
    "bold_purple": "1;38;5;141", "bold_teal": "1;38;5;30",
    "bold_gold": "1;38;5;220",
}

# restrained palette: gray, white, orange, green
C_SAFFRON = "#ff9933"
C_SAFFRON_HI = "#ffc966"
C_INDIA_WHITE = "#f8fafc"
C_SLATE = "#94a3b8"
C_GRAY = "#64748b"
C_INDIA_GREEN = "#16a34a"
C_INDIA_GREEN_HI = "#4ade80"
C_INDIA_GREEN_LO = "#15803d"
C_GREEN = "#4ade80"

# legacy aliases mapped to the 4-color palette (gray, white, orange, green)
C_CYAN = C_SLATE
C_BLUE = C_INDIA_WHITE
C_VIOLET = C_SLATE
C_PINK = C_SAFFRON
C_GOLD = C_SAFFRON
C_RED = C_SAFFRON
C_CHAKRA = C_INDIA_WHITE


# ════════════════════════════════════════════════════════════════
#  COLOUR HELPERS
# ════════════════════════════════════════════════════════════════

def _hex_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _hex_lerp(c1: str, c2: str, t: float) -> str:
    r1, g1, b1 = _hex_rgb(c1)
    r2, g2, b2 = _hex_rgb(c2)
    return (f"#{int(_lerp(r1, r2, t)):02x}{int(_lerp(g1, g2, t)):02x}"
            f"{int(_lerp(b1, b2, t)):02x}")


def gradient_colors(text: str, c1: str, c2: str) -> list[str]:
    """Per-character truecolor codes interpolating c1 -> c2."""
    r1, g1, b1 = _hex_rgb(c1)
    r2, g2, b2 = _hex_rgb(c2)
    n = max(len(text) - 1, 1)
    out = []
    for i, ch in enumerate(text):
        t = i / n
        r, g, b = int(_lerp(r1, r2, t)), int(_lerp(g1, g2, t)), int(_lerp(b1, b2, t))
        out.append(f"\x1b[38;2;{r};{g};{b}m{ch}")
    return out


def gradient_text(text: str, c1: str, c2: str, enabled: bool = True) -> str:
    if not enabled or not text:
        return text
    return "".join(gradient_colors(text, c1, c2)) + "\x1b[0m"


def rainbow_text(text: str, enabled: bool = True) -> str:
    """Cycle through the hyperflow palette across the string."""
    if not enabled or not text:
        return text
    palette = [C_SAFFRON, C_INDIA_WHITE, C_INDIA_GREEN, C_SLATE]
    out = []
    for i, ch in enumerate(text):
        c = palette[(i * len(palette)) // max(len(text), 1) % len(palette)]
        r, g, b = _hex_rgb(c)
        out.append(f"\x1b[38;2;{r};{g};{b}m{ch}")
    return "".join(out) + "\x1b[0m"


# ════════════════════════════════════════════════════════════════
#  IMAGE  ->  DENSE BRAILLE
# ════════════════════════════════════════════════════════════════

def _bat_silhouette(size: tuple[int, int] = (900, 450)):
    """Generic bat silhouette (white on black), drawn with Pillow.
    Used as a built-in demo when you don't pass an image."""
    from PIL import Image, ImageDraw

    W, H = size
    half = [  # (dx from centre, y) — right half, top -> bottom
        (0.000, 0.24), (0.030, 0.06), (0.062, 0.22), (0.120, 0.22),
        (0.230, 0.15), (0.360, 0.10), (0.470, 0.20), (0.500, 0.34),
        (0.430, 0.40), (0.390, 0.52), (0.320, 0.44), (0.270, 0.66),
        (0.200, 0.52), (0.150, 0.76), (0.085, 0.58), (0.040, 0.62),
        (0.000, 0.70),
    ]
    right = [(0.5 + dx, y) for dx, y in half]
    left = [(0.5 - dx, y) for dx, y in reversed(half)]
    pts = [(x * W, y * H) for x, y in right + left[1:-1]]
    img = Image.new("RGB", (W, H), (0, 0, 0))
    ImageDraw.Draw(img).polygon(pts, fill=(255, 255, 255))
    return img


def _load_image(src):
    from PIL import Image

    if src is None:
        return _bat_silhouette()
    if hasattr(src, "convert"):
        return src
    if str(src).startswith(("http://", "https://")):
        req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0"})
        return Image.open(io.BytesIO(urllib.request.urlopen(req, timeout=20).read()))
    return Image.open(src)


def image_to_braille(src=None, cols: int = 100, invert: bool = False,
                     threshold: int | None = None, color: bool = False,
                     edges: bool = False) -> list[str]:
    """
    src        file path, http(s) URL, PIL image, or None (built-in bat demo)
    cols       width in terminal chars (each char = 2x4 dots)
    invert     use if your logo is dark on a light/transparent background
    threshold  None = Floyd-Steinberg dithering (densest, best detail)
               0-255 = hard black/white cut (cleaner for logos)
    color      tint each cell with the image's average colour
    edges      outline-only mode (sketchy look)
    """
    from PIL import Image, ImageFilter, ImageOps

    img = _load_image(src).convert("RGBA")
    bg = Image.new("RGBA", img.size, (0, 0, 0, 255))
    img = Image.alpha_composite(bg, img).convert("RGB")

    w = cols * 2
    h = max(4, int(img.height * w / img.width))
    h -= h % 4
    img = img.resize((w, h), Image.LANCZOS)

    gray = ImageOps.autocontrast(img.convert("L"))
    if invert:
        gray = ImageOps.invert(gray)
    if edges:
        gray = ImageOps.autocontrast(gray.filter(ImageFilter.FIND_EDGES))
    if threshold is not None:
        bw = gray.point(lambda p: 255 if p > threshold else 0)
    else:
        bw = gray.convert("1")  # Floyd-Steinberg dither

    px, rgb = bw.load(), img.load()
    lines = []
    for cy in range(0, h, 4):
        row = []
        for cx in range(0, w, 2):
            bits = r = g = b = n = 0
            for dy in range(4):
                for dx in range(2):
                    if px[cx + dx, cy + dy]:
                        bits |= _BIT[dy][dx]
                        pr, pg, pb = rgb[cx + dx, cy + dy]
                        r += pr; g += pg; b += pb; n += 1
            ch = chr(0x2800 + bits)
            if color and n:
                ch = f"\x1b[38;2;{r // n};{g // n};{b // n}m{ch}"
            row.append(ch)
        lines.append("".join(row) + ("\x1b[0m" if color else ""))
    return lines


# ════════════════════════════════════════════════════════════════
#  CONSOLE
# ════════════════════════════════════════════════════════════════

class Console:
    def __init__(self, file=None) -> None:
        self.file = file or sys.stdout
        try:
            self.file.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        self.color = bool(getattr(self.file, "isatty", lambda: False)())
        if self.color and sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.kernel32.SetConsoleMode(
                    ctypes.windll.kernel32.GetStdHandle(-11), 7)
            except Exception:
                pass

    # ---------- primitives ----------

    def paint(self, style: str, text: str) -> str:
        if not self.color:
            return text
        if style.startswith("#"):
            r, g, b = _hex_rgb(style)
            return f"\x1b[38;2;{r};{g};{b}m{text}\x1b[0m"
        return f"\x1b[{_C.get(style, style)}m{text}\x1b[0m"

    def gradient(self, text: str, c1: str = C_SAFFRON, c2: str = C_INDIA_WHITE) -> str:
        return gradient_text(text, c1, c2, self.color)

    def rainbow(self, text: str) -> str:
        return rainbow_text(text, self.color)

    def line(self, text: str = "") -> None:
        print(text, file=self.file, flush=True)

    def dim(self, text: str) -> None:
        self.line(self.paint("dim", text))

    def rule(self, char: str = "─", width: int = 60) -> None:
        self.line(self.tricolor(char * width, width))

    def tricolor(self, text: str, width: int | None = None) -> str:
        """Saffron | white | green segments — the flag bar."""
        if not self.color or not text:
            return text
        n = width or len(text)
        third = max(1, n // 3)
        segs = [(C_SAFFRON, C_SAFFRON_HI, third),
                (C_INDIA_WHITE, C_SLATE, n - 2 * third),
                (C_INDIA_GREEN, C_INDIA_GREEN_HI, third)]
        out, pos = [], 0
        for c1, c2, ln in segs:
            piece = text[pos:pos + ln]
            out.extend(gradient_colors(piece, c1, c2))
            pos += ln
        return "".join(out) + "\x1b[0m"

    # ---------- badges & chips ----------

    def badge(self, label: str, style: str = "bold_cyan") -> str:
        chip = f" {label} "
        if not self.color:
            return f"[{label}]"
        return self.paint(style, "⟦") + self.paint(style, chip) \
            + self.paint(style, "⟧")

    def chip(self, label: str, fg: str = C_CYAN, bg: str = "#1e293b") -> str:
        if not self.color:
            return f"[{label}]"
        r, g, b = _hex_rgb(fg)
        br, bg_, bb = _hex_rgb(bg)
        return (f"\x1b[38;2;{r};{g};{b}m\x1b[48;2;{br};{bg_};{bb}m"
                f" {label} \x1b[0m")

    # ---------- animated output ----------

    def _type_gradient(self, text: str, c1: str, c2: str,
                       cps: float = 1600) -> None:
        """Reveal a line char-by-char, each char in its gradient color."""
        if not self.color:
            self.line(text)
            return
        cols = gradient_colors(text, c1, c2)
        delay = 1.0 / cps
        for code in cols:
            self.file.write(code)
            self.file.flush()
            time.sleep(delay * 8)
        self.file.write("\x1b[0m\n")
        self.file.flush()

    def _sweep_rule(self, width: int = 60) -> None:
        """Draw the tricolor rule left-to-right like a scanline."""
        if not self.color:
            self.line("─" * width)
            return
        third = max(1, width // 3)
        cols = (gradient_colors("─" * third, C_SAFFRON, C_SAFFRON_HI)
                + gradient_colors("─" * (width - 2 * third), C_INDIA_WHITE, C_SLATE)
                + gradient_colors("─" * third, C_INDIA_GREEN, C_INDIA_GREEN_HI))
        for i in range(0, width, 4):
            chunk = "".join(cols[i:i + 4])
            self.file.write("\x1b[2K" + chunk if i == 0 else chunk)
            self.file.flush()
            time.sleep(0.012)
        self.file.write("\x1b[0m\n")
        self.file.flush()

    def banner(self, art: str, animate: bool = True) -> None:
        lines = art.strip("\n").splitlines()
        n = len(lines)
        palette = []
        for i in range(n):
            band = i / max(n - 1, 1)
            if band < 0.4:
                t = band / 0.4
                c1 = _hex_lerp(C_SAFFRON, C_SAFFRON_HI, t)
                c2 = _hex_lerp("#ffd9a0", C_SAFFRON, t)
            elif band < 0.65:
                c1, c2 = C_INDIA_WHITE, C_SLATE
            else:
                t = (band - 0.65) / 0.35
                c1 = _hex_lerp(C_INDIA_GREEN_HI, C_INDIA_GREEN, t)
                c2 = _hex_lerp(C_INDIA_GREEN, C_INDIA_GREEN_LO, t)
            palette.append((c1, c2))
        reveal = animate and self.color
        for i, line in enumerate(lines):
            c1, c2 = palette[i]
            if reveal:
                self._type_gradient(line, c1, c2)
            else:
                self.line(gradient_text(line, c1, c2, self.color))
        self._sweep_rule(60)

    def show_image(self, src=None, cols: int = 100, animate: bool = True,
                   tint: bool = False, glow: tuple[str, str] = (C_GOLD, C_SAFFRON),
                   center: bool = False, pad_left: int | None = None,
                   **kw) -> None:
        """Render any image as dense braille dots.
        tint=True keeps image colours; otherwise a vertical `glow` gradient."""
        lines = image_to_braille(src, cols=cols, color=tint, **kw)
        pad = 0
        if pad_left is not None:
            pad = max(0, pad_left)
        elif center:
            try:
                pad = max(0, (os.get_terminal_size().columns - cols) // 2)
            except Exception:
                pad = 0
        for i, ln in enumerate(lines):
            if pad:
                ln = " " * pad + ln
            if tint or not self.color:
                self.line(ln)
            else:
                t = i / max(len(lines) - 1, 1)
                self.line(self.paint(_hex_lerp(glow[0], glow[1], t), ln))
            if animate and self.color:
                time.sleep(0.02)

    def heading(self, text: str) -> None:
        arrow = self.paint(C_SAFFRON, "▸") if self.color else "▸"
        label = gradient_text(text, C_INDIA_WHITE, C_SLATE, self.color)
        self.line("  " + arrow + " " + label)

    def section(self, title: str) -> None:
        bar = (gradient_text("─" * 46, "#1e293b", "#0f172a", self.color)
               if self.color else "─" * 46)
        self.line()
        self.line(bar)
        self.line("  " + self.paint("bold",
                  gradient_text(title, C_SAFFRON, C_GOLD, self.color))
                  + "  " + self.paint("dim", "─" * max(4, 44 - len(title))))
        self.line(bar)

    def typewrite(self, text: str, cps: int = 500) -> None:
        """Stream text character-by-character. Instant when piped."""
        if not self.color or cps <= 0:
            self.line(text)
            return
        delay = 1.0 / cps
        out = self.file
        for ch in text:
            out.write(ch)
            out.flush()
            if ch != "\n":
                time.sleep(delay)
        self.line()

    def stream(self, text: str) -> None:
        """Typewriter for assistant output; instant for non-tty."""
        if not getattr(self.file, "isatty", lambda: False)():
            self.line(text)
            return
        self.typewrite(text, cps=700)

    # ---------- status ----------

    def kv(self, key: str, value: str) -> None:
        self.line(f"  {self.paint('dim', key + ':')} {value}")

    def ok(self, text: str) -> None:
        self.line(self.paint(C_GREEN, "✓") + f" {text}")

    def warn(self, text: str) -> None:
        self.line(self.paint(C_GOLD, "!") + f" {text}")

    def fail(self, text: str) -> None:
        self.line(self.paint(C_RED, "✗") + f" {text}")

    def info(self, text: str) -> None:
        self.line(self.paint(C_SLATE, "·") + f" {text}")

    def panel(self, title: str, rows: list[tuple[str, str]],
              accent: str = C_SAFFRON) -> None:
        body = [f" {k:<18}{v}" for k, v in rows]
        width = max(len(title) + 4, *(len(r) for r in body)) + 4
        bar = "─" * width
        if self.color:
            edge = self.paint(C_SLATE, "│")
            tl = self.paint(C_SLATE, "┌")
            tr = self.paint(C_SLATE, "┐")
            bl = self.paint(C_SLATE, "└")
            br = self.paint(C_SLATE, "┘")
            ml = self.paint(C_SLATE, "├")
            mr = self.paint(C_SLATE, "┤")
            hz = self.paint(C_SLATE, bar)
        else:
            edge, tl, tr, bl, br, ml, mr = "│", "┌", "┐", "└", "┘", "├", "┤"
            hz = bar
        self.line(tl + hz + tr)
        title_str = self.paint("bold", self.paint(accent, title)) if self.color else title
        self.line(edge + " " + title_str + (" " * max(0, width - 2 - len(title))) + " " + edge)
        self.line(ml + hz + mr)
        for r in body:
            self.line(edge + r.ljust(width - 2) + " " + edge)
        self.line(bl + hz + br)

    def table(self, title: str, headers: list[str], rows: list[tuple],
              accent: str = C_SLATE) -> None:
        data = [list(map(str, headers))] + [list(map(str, r)) for r in rows]
        ncol = len(headers)
        widths = [max(len(row[i]) for row in data) for i in range(ncol)]

        def numeric(c: str) -> bool:
            t = c.strip().rstrip("s%").replace(",", "")
            try:
                float(t)
                return True
            except ValueError:
                return False

        right = [False] * ncol
        for i in range(1, ncol):
            cells = [row[i] for row in data[1:]]
            right[i] = bool(cells) and all(numeric(c) for c in cells)

        inner = sum(w + 2 for w in widths) + (ncol - 1)

        def hline(left: str, mid: str, right_: str) -> str:
            return left + mid.join("─" * (w + 2) for w in widths) + right_

        def row_line(cells: list[str], header: bool = False) -> str:
            parts = []
            for i, (c, w) in enumerate(zip(cells, widths)):
                body = c.rjust(w) if right[i] else c.ljust(w)
                if header and self.color:
                    body = self.paint("bold", body)
                parts.append(" " + body + " ")
            return edge("│") + edge("│").join(parts) + edge("│")

        edge = lambda s: self.paint(accent, s) if self.color else s  # noqa: E731
        title_str = self.paint("bold", self.paint(C_SAFFRON, title)) if self.color else title
        self.line(edge(hline("┌", "┬", "┐")))
        self.line(edge("│") + " " + title_str + (" " * max(0, inner - 2 - len(title))) + " " + edge("│"))
        self.line(edge(hline("├", "┼", "┤")))
        self.line(row_line(data[0], header=True))
        self.line(edge(hline("├", "┼", "┤")))
        for r in data[1:]:
            self.line(row_line(r))
        self.line(edge(hline("└", "┴", "┘")))

    def box(self, title: str, text: str, accent: str = C_SAFFRON,
            width: int | None = None) -> None:
        try:
            tw = os.get_terminal_size().columns
        except Exception:
            tw = 80
        w = max(20, min(width or 78, tw - 2))
        inner = w - 4
        lines: list[str] = []
        for para in str(text).splitlines() or [""]:
            lines.extend(textwrap.wrap(para, inner) or [""])

        def edge(s: str) -> str:
            return self.paint(accent, s) if self.color else s

        title_str = self.paint("bold", self.paint(C_INDIA_WHITE, title)) if self.color else title
        self.line(edge("┌" + "─" * (w - 2) + "┐"))
        self.line(edge("│") + " " + title_str + (" " * max(0, inner - len(title))) + " " + edge("│"))
        self.line(edge("├" + "─" * (w - 2) + "┤"))
        for ln in lines:
            self.line(edge("│") + " " + ln.ljust(inner) + " " + edge("│"))
        self.line(edge("└" + "─" * (w - 2) + "┘"))

    def divider(self, width: int | None = None) -> None:
        """Subtle horizontal gray divider line separating CLI sections."""
        try:
            tw = os.get_terminal_size().columns
        except Exception:
            tw = 80
        w = max(24, min(width or 88, tw - 2))
        line = "─" * w
        self.line(self.paint(C_GRAY, line) if self.color else line)

    def markdown_block(self, title: str, text: str, accent: str = C_INDIA_GREEN,
                       width: int | None = None) -> None:
        """Render Markdown in a clean, borderless Claude Code-style section."""
        from Agents.Utils.MarkdownRenderer import render_markdown

        try:
            tw = os.get_terminal_size().columns
        except Exception:
            tw = 96
        w = max(32, min(width or 92, tw - 4))
        self.divider(w + 2)
        dot = self.paint(accent, "●") if self.color else "*"
        hdr = self.paint("bold", self.paint(C_INDIA_WHITE, title)) if self.color else title
        self.line(f"{dot} {hdr}")
        self.line()
        for ln in render_markdown(str(text), width=w, color=self.color):
            self.line(f"  {ln}" if ln else "")

    def markdown_box(self, title: str, text: str, accent: str = C_INDIA_GREEN,
                     width: int | None = None) -> None:
        """Render Markdown cleanly without heavy box borders."""
        self.markdown_block(title, text, accent=accent, width=width)

    def cli_stream_printer(self):
        """Return a live stream callback printing LLM reasoning in gray."""
        console = self

        class _CliStreamPrinter:
            def __init__(self) -> None:
                self._in_reasoning = False
                self._line_col = 0
                self._paused = False

            def __call__(self, kind: str, chunk: str) -> None:
                if not chunk:
                    return
                if kind == "reasoning":
                    with _IO_LOCK:
                        if not self._paused:
                            pause_spinners()
                            self._paused = True
                        if not self._in_reasoning:
                            if console.color:
                                sys.stdout.write("\r\x1b[2K")
                            hdr = (console.paint(C_GRAY, "· thinking\n  ")
                                   if console.color else "· thinking\n  ")
                            sys.stdout.write(hdr)
                            self._in_reasoning = True
                            self._line_col = 2
                        text = str(chunk).replace("\r", "")
                        for ch in text:
                            if ch == "\n":
                                sys.stdout.write("\n  ")
                                self._line_col = 2
                            else:
                                if console.color:
                                    sys.stdout.write(f"\x1b[38;2;148;163;184m{ch}\x1b[0m")
                                else:
                                    sys.stdout.write(ch)
                                self._line_col += 1
                                if self._line_col >= 88 and ch == " ":
                                    sys.stdout.write("\n  ")
                                    self._line_col = 2
                        sys.stdout.flush()
                elif kind == "content":
                    self.flush()

            def flush(self) -> None:
                with _IO_LOCK:
                    if self._in_reasoning:
                        sys.stdout.write("\x1b[0m\n")
                        sys.stdout.flush()
                        self._in_reasoning = False
                        self._line_col = 0
                    if self._paused:
                        self._paused = False
                        resume_spinners()

        return _CliStreamPrinter()

    def progress(self, label: str, ratio: float, width: int = 28) -> str:
        """Braille-dot progress bar (smooth, 8 sub-steps per cell)."""
        ratio = max(0.0, min(1.0, ratio))
        total = int(ratio * width * 4)  # 4 fill levels per cell, per column pair
        full, rem = divmod(total, 4)
        partial = ["", "⡀", "⣀", "⣄"]  # growing dots in the leading cell
        filled = "⣿" * full + (partial[rem] if full < width else "")
        empty = "⣀" * (width - len(filled))
        pct = f"{ratio * 100:5.1f}%"
        if self.color:
            bar = (gradient_text(filled, C_SAFFRON, C_SAFFRON_HI, True)
                   + gradient_text(empty, "#334155", "#1e293b", True))
            return f"{self.paint('dim', label + ' ')}{bar} {self.paint('dim', pct)}"
        return f"{label} {filled}{empty} {pct}"

    def steps(self, current: int, total: int, label: str = "") -> str:
        dots = []
        for i in range(total):
            if i < current:
                dots.append(self.paint(C_INDIA_GREEN, "●"))
            elif i == current:
                dots.append(self.paint(C_SAFFRON, "◉"))
            else:
                dots.append(self.paint("dim", "○"))
        suffix = f" {self.paint('dim', label)}" if label else ""
        return " ".join(dots) + suffix

    def farewell(self) -> None:
        text = "finance harness session ended"
        if self.color:
            self.line()
            self.line("  " + self.paint(C_SAFFRON, "● ") + self.paint(C_INDIA_WHITE, text))
        else:
            self.line(text)


# ════════════════════════════════════════════════════════════════
#  SPINNER
# ════════════════════════════════════════════════════════════════

class Spinner:
    _active: list["Spinner"] = []

    def __init__(self, label: str, file=None, min_time: float = 0.0,
                 style: str = C_CYAN, frames: str = "dots",
                 hue_cycle: bool = True) -> None:
        self.label = label
        self.style = style
        self.frames_name = "dots"
        self.hue_cycle = hue_cycle and bool(getattr(file or sys.stdout, "isatty",
                                                    lambda: False)())
        self.file = file or sys.stdout
        self.min_time = min_time
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._thread: threading.Thread | None = None
        self._t0 = 0.0
        self._i = 0
        self.result: str | None = None
        self._console = Console(self.file)

    def pause(self) -> None:
        self._pause.set()

    def resume(self) -> None:
        self._pause.clear()

    _PALETTE = [C_SAFFRON, C_INDIA_WHITE, C_INDIA_GREEN]

    def _frame_color(self, i: int) -> str:
        if not self.hue_cycle:
            return self.style
        return self._PALETTE[(i // 12) % len(self._PALETTE)]

    def _flow_label(self, offset: int) -> str:
        if not self._console.color:
            return self.label
        return self._console.paint("#e2e8f0", self.label)

    @staticmethod
    def _fmt_elapsed(s: float) -> str:
        return f"{int(s // 60)}:{s % 60:04.1f}" if s >= 60 else f"{s:5.1f}s"

    def _run(self) -> None:
        if not self._console.color:
            sets = [_ASCII]
        elif self.frames_name == "auto":
            sets = [_FRAMES[n] for n in _AUTO_SETS]
        else:
            sets = [_FRAMES[self.frames_name]]
        set_i = 0
        while not self._stop.is_set():
            if self._pause.is_set():
                self._stop.wait(0.05)
                continue
            frames = sets[set_i]
            frame = frames[self._i % len(frames)]
            elapsed = time.monotonic() - self._t0
            elapsed_str = f"{self._fmt_elapsed(elapsed):>7}"
            dots = ("." * (self._i % 4)).ljust(3)
            if self._console.color:
                f = self._console.paint(self._frame_color(self._i), frame)
                label = self._flow_label(self._i)
                sep = self._console.paint("dim", "│")
                timer = self._console.paint("#94a3b8", elapsed_str)
                dot_txt = self._console.paint("dim", dots)
            else:
                f = frame
                label = self.label
                sep = "|"
                timer = elapsed_str
                dot_txt = dots
            with _IO_LOCK:
                if not self._pause.is_set() and not self._stop.is_set():
                    sys.stdout.write(f"\r\x1b[2K  {f}  {label} {dot_txt}  {sep} {timer}")
                    sys.stdout.flush()
            self._i += 1
            if len(sets) > 1 and self._i % 48 == 0:
                set_i = (set_i + 1) % len(sets)
                self._i = 0
            self._stop.wait(0.08)

    def __enter__(self) -> "Spinner":
        self._t0 = time.monotonic()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        Spinner._active.append(self)
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        if self in Spinner._active:
            Spinner._active.remove(self)
        if self._thread:
            self._thread.join(timeout=0.5)
        remaining = self.min_time - (time.monotonic() - self._t0)
        if remaining > 0:
            time.sleep(remaining)
        with _IO_LOCK:
            sys.stdout.write("\r\x1b[2K")
            sys.stdout.flush()
            if self.result:
                print(self.result, file=self.file, flush=True)

    def done(self, text: str | None = None) -> None:
        elapsed = self._fmt_elapsed(max(0.0, time.monotonic() - self._t0)).strip()
        if text is not None:
            self.result = text
        elif self._console.color:
            self.result = (
                "  "
                + self._console.paint(C_INDIA_GREEN, "✓")
                + "  "
                + self._console.paint("#e2e8f0", self.label)
                + "  "
                + self._console.paint("dim", f"({elapsed})")
            )
        else:
            self.result = f"  ✓  {self.label}  ({elapsed})"


def pause_spinners() -> None:
    for sp in list(Spinner._active):
        sp.pause()


def resume_spinners() -> None:
    for sp in list(Spinner._active):
        sp.resume()


# ════════════════════════════════════════════════════════════════
#  EVENT PRINTER
# ════════════════════════════════════════════════════════════════

_TOOL_STYLES = [
    ("mcp_agent-browser", C_SAFFRON, "browser"),
    ("mcp_aspose", C_INDIA_GREEN, "excel"),
    ("mcp_", C_SLATE, "mcp"),
    ("read_file", C_INDIA_WHITE, "file"), ("write_file", C_INDIA_WHITE, "file"),
    ("edit_file", C_INDIA_WHITE, "file"), ("apply_patch", C_INDIA_WHITE, "file"),
    ("list_dir", C_INDIA_WHITE, "file"), ("find_files", C_INDIA_WHITE, "file"),
    ("search", C_INDIA_WHITE, "file"), ("find_symbol", C_INDIA_WHITE, "file"),
    ("repo_map", C_INDIA_WHITE, "file"),
    ("run_tests", C_INDIA_GREEN, "verify"), ("run_linter", C_INDIA_GREEN, "verify"),
    ("run_typecheck", C_INDIA_GREEN, "verify"), ("build", C_INDIA_GREEN, "verify"),
    ("shell", C_SAFFRON, "shell"), ("run_command", C_SAFFRON, "shell"),
    ("remember", C_INDIA_GREEN, "memory"), ("recall", C_INDIA_GREEN, "memory"),
    ("past_runs", C_INDIA_GREEN, "memory"),
    ("update_plan", C_SLATE, "plan"),
    ("delegate", C_SAFFRON, "agent"),
    ("background_agent", C_SAFFRON, "agent"),
    ("background_agents", C_SAFFRON, "agent"),
    ("run_swarm", C_SAFFRON, "swarm"), ("run_agent_graph", C_SAFFRON, "graph"),
    ("message_agent", C_SLATE, "a2a"), ("agent_directory", C_SLATE, "a2a"),
]


def _tool_style(name: str) -> tuple[str, str]:
    n = name.lower()
    for prefix, color, kind in _TOOL_STYLES:
        if n.startswith(prefix):
            return color, kind
    return C_SLATE, "tool"


_ORCH_COLORS = {"swarm": C_SAFFRON, "graph": C_INDIA_GREEN, "a2a": C_SLATE}


def event_printer(console: Console) -> Callable:
    def _print(ev) -> None:
        d = ev.data
        if ev.type == "ToolCall":
            name = str(d.get("name"))
            color, kind = _tool_style(name)
            if name == "update_plan":
                raw_items = (d.get("arguments") or {}).get("items") or []
                console.line("  " + console.paint(C_SLATE, "▸")
                             + " " + console.chip("plan", C_SLATE)
                             + " " + console.paint("bold", f"dynamic plan ({len(raw_items)} steps)"))
                for raw in raw_items[:10]:
                    line = str(raw).strip()
                    if line.startswith(("[x]", "[X]")):
                        title = line[3:].strip()
                        console.line("    " + console.paint(C_GREEN, "✓") + " " + console.paint("dim", title[:96]))
                    elif line.startswith("[>]"):
                        title = line[3:].strip()
                        console.line("    " + console.paint(C_GOLD, "⠿") + " " + console.paint("bold", title[:96]))
                    elif line.startswith("[!]"):
                        title = line[3:].strip()
                        console.line("    " + console.paint(C_RED, "✗") + " " + console.paint("dim", title[:96]))
                    else:
                        title = line[3:].strip() if line.startswith(("[ ]", "[-]")) else line
                        console.line("    " + console.paint("dim", "○ " + title[:96]))
                return
            args = ", ".join(f"{k}={str(v)[:48]}" for k, v in
                             (d.get("arguments") or {}).items())
            console.line("  " + console.paint(color, "▸")
                         + " " + console.chip(kind, color)
                         + " " + console.paint("bold", name)
                         + console.paint("dim", f"  {args}"))
        elif ev.type == "ToolResult":
            name = str(d.get("name"))
            if name == "update_plan" and not d.get("is_error"):
                return
            color, _ = _tool_style(name)
            head = (d.get("content") or "").strip().splitlines()
            head = head[0][:110] if head else ""
            if d.get("is_error"):
                mark = console.paint(C_SAFFRON, "◂")
                tail = console.paint("dim", head)
            else:
                mark = console.paint(color, "◂")
                tail = console.paint("dim", head)
            console.line("  " + mark + " " + console.paint("dim", name)
                         + " " + tail)
        elif ev.type == "ModelResponse":
            reasoning = (d.get("reasoning") or "").strip()
            if reasoning:
                console.line(console.paint(C_GRAY, "· thinking") if console.color else "· thinking")
                for rline in reasoning.splitlines()[:8]:
                    console.line("  " + console.paint(C_SLATE, rline[:100]))
            n = len(d.get("tool_calls") or [])
            if n:
                console.dim(f"  {console.paint(C_SAFFRON, '✦')} {n} tool call(s)")
        elif ev.type == "Compaction":
            console.warn(f"  compacted {d.get('dropped_messages')} messages "
                         f"({d.get('tokens_before')} → {d.get('tokens_after')} tok)")
        elif ev.type == "BackgroundTask":
            status = str(d.get("status", ""))
            name = str(d.get("name", ""))
            kind = str(d.get("kind", "tool"))
            tid = str(d.get("task_id", ""))[:8]
            color = {"completed": C_GREEN, "failed": C_RED,
                     "cancelled": C_GOLD}.get(status, C_CYAN)
            mark = {"queued": "…", "working": "◌", "completed": "✓",
                    "failed": "✗", "cancelled": "■"}.get(status, "•")
            console.line("  " + console.paint(color, mark)
                         + " " + console.paint("dim", f"bg:{kind}")
                         + " " + console.paint("bold", name)
                         + console.paint("dim", f"  {tid} {status}"))
        elif ev.type == "BackgroundWait":
            tasks = d.get("tasks") or []
            names = ", ".join(f"{t.get('name')}({t.get('status')})" for t in tasks[:6])
            if d.get("phase") == "start":
                console.dim(f"    {console.paint(C_GOLD, '⏳')} waiting for "
                            f"{len(tasks)} background task(s): {names}")
            elif d.get("idle"):
                console.dim(f"    {console.paint(C_GREEN, '✓')} background tasks settled")
            elif tasks:
                console.warn(f"    background wait timed out; "
                             f"{len(tasks)} task(s) still running")
        elif ev.type in ("multiagent_event", "MultiAgent"):
            orch = str(d.get("orchestrator", "agent"))
            kind = str(d.get("kind", ""))
            node = str(d.get("node_id") or d.get("name") or "")
            status = str(d.get("status", ""))
            color = _ORCH_COLORS.get(orch, C_CYAN)
            if kind == "handoff":
                console.line("  " + console.paint(color, "⇄")
                             + " " + console.paint("dim", f"{orch} handoff")
                             + " " + console.paint("bold", f"{d.get('from_node')} → {node}")
                             + console.paint("dim", f"  {str(d.get('message', ''))[:80]}"))
            elif kind == "node_start":
                console.line("  " + console.paint(color, "▸")
                             + " " + console.paint("dim", f"{orch}:{node}")
                             + " " + console.paint("bold", str(d.get("name") or node))
                             + console.paint("dim", "  started"))
            elif kind == "node_stop":
                mark = "✓" if status == "completed" else "✗"
                mark_color = C_GREEN if status == "completed" else C_RED
                console.line("  " + console.paint(mark_color, mark)
                             + " " + console.paint("dim", f"{orch}:{node}")
                             + " " + console.paint("dim", status)
                             + console.paint("dim", f"  {str(d.get('result_preview', ''))[:80]}"))
            elif kind == "message":
                mark = {"executing": "▸", "completed": "✓", "failed": "✗"}.get(status, "·")
                mark_color = {"executing": color, "completed": C_GREEN,
                              "failed": C_RED}.get(status, C_CYAN)
                console.line("  " + console.paint(mark_color, mark)
                             + " " + console.paint("dim", f"a2a → {node}")
                             + console.paint("dim", f"  {status}"))
        elif ev.type == "Approval" and not d.get("allowed"):
            console.warn(f"  denied {d.get('name')} ({d.get('risk')}): {d.get('reason')}")
        elif ev.type == "Error":
            console.fail(f"  {d.get('kind')}: {d.get('message')}")
        elif ev.type == "Final":
            status = str(d.get("status"))
            color = C_GREEN if status == "done" else C_RED
            console.line("  " + console.paint(color, "■") + " "
                         + console.paint("bold", f"run {status}")
                         + console.paint("dim", f"  ({d.get('steps', '?')} steps)"))

    def print_event(ev) -> None:
        with _IO_LOCK:
            pause_spinners()
            try:
                if console.color:
                    sys.stdout.write("\r\x1b[2K")
                    sys.stdout.flush()
                _print(ev)
            finally:
                resume_spinners()

    return print_event


# ════════════════════════════════════════════════════════════════
#  DEMO   python -m Application.Cli.Console [image_path_or_url]
#         [--invert] [--edges] [--tint] [--cols N]
# ════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    src = args[0] if args else None  # None -> built-in bat silhouette

    c = Console()

    for style in ("braille", "dots", "snake", "wave", "helix", "scan",
                  "rain", "fill", "pulse", "auto"):
        with Spinner(f"loading {style}", frames=style) as sp:
            time.sleep(0.8)
            sp.done()

    for i in range(0, 101, 5):
        sys.stdout.write("\r" + c.progress("downloading", i / 100))
        sys.stdout.flush()
        time.sleep(0.015)
    c.line()

    c.section("image render")
    cols = 110
    for a in sys.argv[1:]:
        if a.startswith("--cols="):
            cols = int(a.split("=", 1)[1])
    c.show_image(
        src,
        cols=cols,
        invert="--invert" in flags,
        edges="--edges" in flags,
        tint="--tint" in flags,
        threshold=128 if src is None else None,
    )
    c.farewell()
