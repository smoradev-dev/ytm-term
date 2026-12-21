"""Widgets visuales del reproductor: carátula en la terminal y barra de progreso clicable."""
from PIL import Image, ImageDraw
from rich.color import Color
from rich.style import Style
from rich.text import Text
from textual.message import Message
from textual.widget import Widget

from backend import fmt_time


def vinyl_placeholder(size=96):
    """Un disco de vinilo dibujado con Pillow, para cuando no suena nada."""
    img = Image.new("RGB", (size, size), (24, 20, 28))
    d = ImageDraw.Draw(img)
    c = size // 2
    d.ellipse((4, 4, size - 4, size - 4), fill=(12, 12, 14))
    for r in range(c - 8, c // 3, -5):                       # surcos
        d.ellipse((c - r, c - r, c + r, c + r), outline=(34, 34, 38))
    lr = c // 3                                              # etiqueta central
    d.ellipse((c - lr, c - lr, c + lr, c + lr), fill=(229, 72, 77))
    d.ellipse((c - 3, c - 3, c + 3, c + 3), fill=(12, 12, 14))
    return img


class Cover(Widget):
    """Dibuja una imagen con '▀': el color de letra es el píxel de arriba y el fondo el de abajo,
    así cada celda de la terminal muestra 2 píxeles y la imagen sale con forma cuadrada."""

    DEFAULT_CSS = "Cover { width: 20; height: 10; }"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.image = vinyl_placeholder()
        self._cache = None

    def set_image(self, img):
        self.image = img or vinyl_placeholder()
        self._cache = None
        self.refresh()

    def render(self):
        cols, rows = self.size.width, self.size.height
        if not cols or not rows:
            return ""
        if self._cache and self._cache[0] == (cols, rows):
            return self._cache[1]
        px = self.image.convert("RGB").resize((cols, rows * 2), Image.LANCZOS).load()
        text = Text()
        for y in range(rows):
            for x in range(cols):
                text.append("▀", Style(color=Color.from_rgb(*px[x, 2 * y]),
                                       bgcolor=Color.from_rgb(*px[x, 2 * y + 1])))
            if y < rows - 1:
                text.append("\n")
        self._cache = ((cols, rows), text)
        return text


class SeekBar(Widget):
    """0:42 ━━━━━━━━●────────── 3:21   — haz clic en la barra para saltar a ese punto."""

    DEFAULT_CSS = "SeekBar { height: 1; }"

    class Seek(Message):
        def __init__(self, fraction):
            super().__init__()
            self.fraction = fraction

    def __init__(self, **kw):
        super().__init__(**kw)
        self.pos = self.length = 0
        self.color = "#e5484d"

    def set(self, pos=None, length=None, color=None):
        if pos is not None:
            self.pos = pos
        if length is not None:
            self.length = length
        if color is not None:
            self.color = color
        self.refresh()

    def _geometry(self):
        left = fmt_time(self.pos) if self.length else "--:--"
        right = fmt_time(self.length)
        return left, right, max(4, self.size.width - len(left) - len(right) - 2)

    def render(self):
        left, right, w = self._geometry()
        filled = min(w - 1, int(w * self.pos / self.length)) if self.length else 0
        t = Text(left + " ", style="dim")
        t.append("━" * filled, style=self.color)
        t.append("●" if self.length else "─", style=f"bold {self.color}" if self.length else "#444444")
        t.append("─" * (w - filled - 1), style="#444444")
        t.append(" " + right, style="dim")
        return t

    def on_click(self, event):
        left, _right, w = self._geometry()
        x = event.x - len(left) - 1
        if self.length and 0 <= x < w:
            self.post_message(self.Seek(x / w))
