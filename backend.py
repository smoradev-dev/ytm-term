"""Parte sin interfaz: búsqueda en YouTube (yt-dlp) y reproducción de audio (libVLC)."""
import colorsys
import io
import threading
import urllib.request

from PIL import Image

import vlc
import yt_dlp

# yt-dlp necesita un motor JavaScript para descifrar los enlaces de audio de YouTube.
YDL_BASE = {"quiet": True, "no_warnings": True, "js_runtimes": {"node": {}}}


def fmt_time(sec):
    if not sec or sec < 0:
        return "--:--"
    sec = int(sec)
    if sec >= 3600:
        return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"
    return f"{sec // 60}:{sec % 60:02d}"


def search(query, limit=25):
    opts = {**YDL_BASE, "extract_flat": "in_playlist", "skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    return [
        {"id": e["id"], "title": e.get("title") or "?",
         "channel": e.get("channel") or e.get("uploader") or "",
         "duration": e.get("duration")}
        for e in info.get("entries", []) if e and e.get("id")
    ]


def stream_url(video_id):
    opts = {**YDL_BASE, "format": "bestaudio/best"}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    # YouTube espera que el audio se pida con la misma identidad con que se obtuvo el enlace.
    return info["url"], info.get("http_headers", {}).get("User-Agent")


def related(video_id, limit=15):
    """Canciones parecidas, sacadas del "Mix" que YouTube arma para cada video (lista RD<id>)."""
    opts = {**YDL_BASE, "extract_flat": "in_playlist", "skip_download": True, "playlistend": limit}
    url = f"https://www.youtube.com/watch?v={video_id}&list=RD{video_id}"
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    return [
        {"id": e["id"], "title": e.get("title") or "?",
         "channel": e.get("channel") or e.get("uploader") or "",
         "duration": e.get("duration"), "auto": True}
        for e in info.get("entries") or [] if e and e.get("id") and e["id"] != video_id
    ]


def cover_image(video_id):
    """Miniatura 16:9 de YouTube recortada al centro en cuadrado, como una carátula."""
    url = f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg"
    with urllib.request.urlopen(url, timeout=10) as r:
        img = Image.open(io.BytesIO(r.read())).convert("RGB")
    w, h = img.size
    side = min(w, h)
    return img.crop(((w - side) // 2, (h - side) // 2, (w + side) // 2, (h + side) // 2))


def accent_color(img, fallback=(229, 72, 77)):
    """Color de acento sacado de la imagen: promedio de sus píxeles más vivos, aclarado."""
    pixels = list(img.convert("RGB").resize((32, 32)).getdata())
    hsv = [colorsys.rgb_to_hsv(r / 255, g / 255, b / 255) for r, g, b in pixels]
    vivid = sorted(hsv, key=lambda c: c[1] * c[2], reverse=True)[: len(hsv) // 6]
    if not vivid or vivid[0][1] < 0.25:          # imagen casi gris: usamos el rojo de siempre
        r, g, b = fallback
    else:
        # El tono no se puede promediar sin más (es un círculo): tomamos el del más vivo.
        h = vivid[0][0]
        s = max(0.5, sum(c[1] for c in vivid) / len(vivid))
        v = max(0.85, sum(c[2] for c in vivid) / len(vivid))
        r, g, b = (int(c * 255) for c in colorsys.hsv_to_rgb(h, s, v))
    return f"#{r:02x}{g:02x}{b:02x}"


def shade(hex_color, factor):
    """Oscurece (factor < 1) un color #rrggbb; sirve para el fondo tenue del reproductor."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return f"#{int(r * factor):02x}{int(g * factor):02x}{int(b * factor):02x}"


def readable_on(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return "#111111" if 0.299 * r + 0.587 * g + 0.114 * b > 150 else "#ffffff"


class Player:
    def __init__(self):
        self.vlc = vlc.Instance("--no-video", "--quiet")
        self.mp = self.vlc.media_player_new()
        self.ended = threading.Event()   # VLC lo marca desde su propio hilo
        self.mp.event_manager().event_attach(
            vlc.EventType.MediaPlayerEndReached, lambda _e: self.ended.set())
        self._volume = 70

    def started(self):
        """True cuando VLC ya está sonando (o en pausa) de verdad."""
        return self.mp.get_state() in (vlc.State.Playing, vlc.State.Paused) and self.mp.get_time() > 0

    def failed(self):
        """Error de VLC, o "terminó" sin haber sonado (le pasa a ~1 de cada 4 enlaces de YouTube)."""
        state = self.mp.get_state()
        return state == vlc.State.Error or (state == vlc.State.Ended and self.mp.get_time() <= 0)

    def play(self, url, user_agent=None, start=0):
        self.ended.clear()
        media = self.vlc.media_new(url)
        if user_agent:
            media.add_option(f":http-user-agent={user_agent}")
        if start:
            media.add_option(f":start-time={start:.1f}")
        self.mp.set_media(media)
        self.mp.play()
        self.mp.audio_set_volume(self._volume)

    def stop(self):
        self.mp.stop()

    def toggle(self):
        self.mp.pause()

    def restart(self):
        self.mp.set_time(0)

    def seek_to(self, sec):
        self.mp.set_time(int(max(0, sec) * 1000))

    def seek(self, delta_s):
        t = self.mp.get_time()
        if t >= 0:
            self.mp.set_time(max(0, t + int(delta_s * 1000)))

    def volume(self, delta=0):
        self._volume = max(0, min(150, self._volume + delta))
        self.mp.audio_set_volume(self._volume)
        return self._volume

    def position(self):
        return max(0, self.mp.get_time() / 1000), max(0, self.mp.get_length() / 1000)

    def paused(self):
        return self.mp.get_state() == vlc.State.Paused
