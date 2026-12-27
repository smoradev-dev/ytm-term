#!/usr/bin/env python3
"""ytm-term: un mini YouTube Music para la terminal, con interfaz Textual."""
import random
import threading
import time

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.command import CommandPalette
from textual.css.query import NoMatches
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Footer, Header, Input, Static

from backend import (Player, accent_color, cover_image, fmt_time, readable_on, related, search,
                     shade, stream_url)
import config
from store import Store
from widgets import Cover, SeekBar

DEFAULT_ACCENT = "#e5484d"
EQ_LEVELS = "▁▂▃▄▅▆▇█"
SAVE_EVERY = 5                  # segundos entre guardados de por dónde va la canción
MAX_RETRIES = 2                 # intentos extra con un enlace nuevo antes de saltar la canción


class Ctl(Button, can_focus=False):
    """Botón que se puede clicar pero no roba el foco del teclado."""


class YTM(App):
    TITLE = "ytm-term"
    SUB_TITLE = "YouTube Music en tu terminal"
    CSS = """
    #search { margin: 0 1; }
    #lists { height: 1fr; }
    DataTable { border: round $panel; background: $surface; }
    DataTable:focus { border: round $accent; }
    #results { width: 3fr; }
    #queue { width: 2fr; }
    DataTable { scrollbar-size-horizontal: 0; }
    #player { height: 12; border: round #e5484d; border-title-style: bold; padding: 0 1; }
    #info { padding-left: 2; background: transparent; }
    #results, #queue { height: 100%; }
    #title { text-style: bold; height: 1; text-wrap: nowrap; text-overflow: ellipsis; }
    #artist { color: $text-muted; height: 1; text-wrap: nowrap; text-overflow: ellipsis; }
    #state { height: 1; margin-top: 1; }
    #spacer { height: 1fr; }
    #seek { margin-bottom: 1; }
    #controls { height: 1; }
    Ctl { height: 1; min-width: 5; border: none; margin-right: 1; background: $panel; }
    #btn-toggle { min-width: 7; text-style: bold; }
    #btn-fav, #btn-shuffle, #btn-repeat, #btn-auto { color: $text-muted; }
    #vol { width: auto; margin-right: 1; }

    /* Modo transparente: "ansi_default" es el fondo propio de tu terminal. */
    App.-transparent Screen, App.-transparent Header, App.-transparent Footer,
    App.-transparent Input, App.-transparent #lists, App.-transparent DataTable,
    App.-transparent DataTable > .datatable--header,
    App.-transparent DataTable > .datatable--odd-row,
    App.-transparent DataTable > .datatable--even-row { background: ansi_default; }
    """
    BINDINGS = [
        Binding("slash", "focus_search", "Buscar"),
        Binding("space", "toggle", "Pausa"),
        Binding("n", "next", "Sig."),
        Binding("b", "prev", "Ant."),
        Binding("a", "enqueue", "Encolar"),
        Binding("d", "remove", "Quitar"),
        Binding("f", "favorite", "Marcar ♥"),
        Binding("v", "show_favorites", "Favoritas"),
        Binding("s", "shuffle", "Aleatorio", show=False),
        Binding("r", "repeat", "Repetir", show=False),
        Binding("left", "seek(-10)", "-10s", show=False, priority=True),
        Binding("right", "seek(10)", "+10s", show=False, priority=True),
        Binding("plus,equals_sign", "volume(5)", "Vol+", show=False),
        Binding("minus", "volume(-5)", "Vol-", show=False),
        Binding("t", "transparency", "Transparencia", show=False),
        Binding("o", "autoplay", "Automática", show=False),
        Binding("escape", "focus_results", show=False),
        Binding("q", "quit", "Salir"),
        # Declararla aquí evita que Textual añada la suya con la etiqueta "palette".
        Binding("ctrl+p", "command_palette", "Opciones", show=False, priority=True),
    ]

    def __init__(self):
        super().__init__()
        self.player = Player()
        self.results, self.queue = [], []
        self.current = None            # índice en self.queue de lo que suena
        self.repeat = "off"            # "off" | "all" | "one"
        self.shuffle = False
        self.failures = 0              # canciones seguidas que no se pudieron reproducir
        self.played = set()            # índices ya sonados en esta vuelta (útil para shuffle)
        self.history = []              # índices en el orden en que sonaron (para "anterior")
        self.gen = 0                   # evita carreras si saltas de canción rápido
        self.lock = threading.Lock()
        self.accent = DEFAULT_ACCENT
        self.loading = False
        self.spin = 0
        self.options = config.load()
        self.transparent = False
        self.autoplay = self.options["autoplay"]
        self.loading_text = "Cargando…"
        self.started_at = 0.0          # cuándo le pasamos el enlace a VLC
        self.retries = 0               # reintentos hechos con la canción actual
        self.max_pos = 0.0             # cuántos segundos llegó a sonar la canción actual
        self.start_at = 0.0            # segundo desde el que se pidió reproducir
        self.parked = None             # canción restaurada sin empezar: segundo en que iba, o None
        self.saved_at = 0.0            # último guardado de la posición
        self.store = Store()
        self.favorites = {t["id"] for t in self.store.favorites()}
        self.showing_favorites = False # el panel izquierdo muestra favoritas, no una búsqueda

    # ------------------------------------------------------------ layout --
    def compose(self) -> ComposeResult:
        yield Header()
        yield Input(placeholder="Busca canciones o artistas y pulsa Enter…", id="search")
        with Horizontal(id="lists"):
            yield DataTable(id="results", cursor_type="row", zebra_stripes=True)
            yield DataTable(id="queue", cursor_type="row")
        with Horizontal(id="player"):
            yield Cover(id="cover")
            with Vertical(id="info"):
                yield Static("Nada sonando", id="title", markup=False)
                yield Static("Pulsa / para buscar música", id="artist", markup=False)
                yield Static(id="state")
                yield Static(id="spacer")
                yield SeekBar(id="seek")
                with Horizontal(id="controls"):
                    yield Ctl("◀◀", id="btn-prev")
                    yield Ctl("▶", id="btn-toggle")
                    yield Ctl("▶▶", id="btn-next")
                    yield Ctl("♥", id="btn-fav")
                    yield Ctl("Aleatorio", id="btn-shuffle")
                    yield Ctl("Repetir", id="btn-repeat")
                    yield Ctl("Auto", id="btn-auto")
                    yield Ctl("−", id="btn-voldown")
                    yield Static(id="vol")
                    yield Ctl("+", id="btn-volup")
        yield Footer()

    def on_mount(self):
        res = self.query_one("#results", DataTable)
        res.border_title = "Resultados"
        res.add_columns(" ", "Título", "Dur.", "Canal")
        q = self.query_one("#queue", DataTable)
        q.border_title = "Cola"
        q.add_columns(" ", "Título", "Dur.")
        self.query_one("#player").border_title = "Reproduciendo"
        self.query_one("#search", Input).focus()
        self.set_interval(0.5, self.tick)
        self.set_interval(0.18, self.animate_eq)
        self.apply_accent(DEFAULT_ACCENT)
        if self.options["theme"] in self.available_themes:
            self.theme = self.options["theme"]
        self.theme_changed_signal.subscribe(self, self.remember_theme)
        self.set_transparency(self.options["transparent"], announce=False)
        self.restore_session()
        if not self.store.persistent:
            self.notify("No se pudo abrir la biblioteca: la cola y los favoritos no se guardarán",
                        severity="warning", timeout=6)

    # ------------------------------------------------------------ sesión --
    def restore_session(self):
        """Recupera la cola y deja la última canción en pausa donde iba; suena al pulsar espacio."""
        self.queue, current, seconds = self.store.load_session()
        if current is not None:
            track = self.queue[current]
            length = track["duration"] or 0
            if length and seconds > length - 10:   # ya casi terminaba: mejor desde el principio
                seconds = 0
            self.current, self.parked = current, seconds
            self.played = {current}
            self.set_track_info(track["title"], track["channel"])
            self.query_one("#seek", SeekBar).set(seconds, length)
            self.load_cover(track, self.gen)
        if self.queue:
            self.query_one("#queue", DataTable).focus()
        self.refresh_queue()
        self.query_one("#queue", DataTable).move_cursor(row=current or 0)

    def current_second(self):
        if self.parked is not None:
            return self.parked
        return self.start_at if self.loading else self.player.position()[0]

    def save_session(self):
        self.store.save_session(self.queue, self.current, self.current_second())
        self.saved_at = time.monotonic()

    # ----------------------------------------------------------- opciones --
    def get_system_commands(self, screen):
        """Los comandos de la paleta (Ctrl+P), en español. Reemplaza los de Textual en inglés."""
        estado = "desactivar" if self.transparent else "activar"
        yield SystemCommand("Transparencia", f"Fondo transparente: {estado} (tecla t)",
                            self.action_transparency)
        estado_auto = "desactivar" if self.autoplay else "activar"
        yield SystemCommand("Reproducción automática",
                            f"Al acabarse la cola, seguir con canciones parecidas: {estado_auto} (tecla o)",
                            self.action_autoplay)
        yield SystemCommand("Tema", "Cambiar los colores de la aplicación", self.action_change_theme)
        if screen.query("HelpPanel"):
            yield SystemCommand("Teclas", "Ocultar el panel de ayuda", self.action_hide_help_panel)
        else:
            yield SystemCommand("Teclas", "Ver todas las teclas disponibles",
                                self.action_show_help_panel)
        if screen.maximized is not None:
            yield SystemCommand("Restaurar", "Volver el panel a su tamaño normal",
                                screen.action_minimize)
        elif screen.focused is not None and screen.focused.allow_maximize:
            yield SystemCommand("Maximizar", "Agrandar el panel seleccionado a toda la pantalla",
                                screen.action_maximize)
        yield SystemCommand("Captura", "Guardar una captura SVG de la pantalla",
                            lambda: self.set_timer(0.1, self.deliver_screenshot))
        yield SystemCommand("Salir", "Cerrar ytm-term", self.action_quit)

    def action_command_palette(self):
        if not CommandPalette.is_open(self):
            self.push_screen(CommandPalette(id="--command-palette", placeholder="Busca una opción…"))

    def search_themes(self):
        from textual.theme import ThemeProvider
        self.push_screen(CommandPalette(providers=[ThemeProvider], placeholder="Busca un tema…"))

    def action_autoplay(self):
        self.autoplay = not self.autoplay
        self.options["autoplay"] = self.autoplay
        config.save(self.options)
        self.update_modes()
        self.notify("Al acabarse la cola seguirá con canciones parecidas" if self.autoplay
                    else "Se detendrá al final de la cola",
                    title=f"Reproducción automática {'activada' if self.autoplay else 'desactivada'}",
                    timeout=2)

    def action_transparency(self):
        self.set_transparency(not self.transparent)

    def set_transparency(self, on, announce=True):
        self.transparent = on
        # Sin esto Textual convierte "ansi_default" a un color fijo y no se vería el fondo.
        # None (y no False) deja que cada tema decida: los temas "ansi-*" lo necesitan.
        self.ansi_color = True if on else None
        self.set_class(on, "-transparent")
        self.apply_accent(self.accent)
        if announce:                   # al arrancar solo se aplica lo ya guardado
            self.options["transparent"] = on
            config.save(self.options)
            self.notify("Se ve el fondo de tu terminal" if on else "Fondo sólido",
                        title=f"Transparencia {'activada' if on else 'desactivada'}", timeout=2)

    def remember_theme(self, theme):
        self.options["theme"] = theme.name
        config.save(self.options)

    # ----------------------------------------------------------- refresco --
    def tick(self):
        try:
            self._tick()
        except NoMatches:      # la app se está cerrando y los widgets ya no existen
            pass

    def _tick(self):
        if self.player.ended.is_set():
            self.player.ended.clear()
            if self.loading:
                pass           # aviso de la canción anterior mientras carga otra: se ignora
            elif self.current is not None and self.max_pos < 3:
                # A veces YouTube entrega un enlace que VLC "termina" al instante sin sonar.
                # No es el final de la canción: es un enlace roto.
                self.song_failed()
                return
            else:
                self.next(ended=True)
        playing = (self.current is not None and not self.loading and self.parked is None
                   and not self.player.paused())
        self.query_one("#btn-toggle", Button).label = "‖" if playing else "▶"
        if self.current is None or self.loading or self.parked is not None:
            return
        if self.watchdog() or self.current is None:
            return
        pos, length = self.player.position()
        self.max_pos = max(self.max_pos, pos - self.start_at)
        if time.monotonic() - self.saved_at > SAVE_EVERY:   # por si cierras la terminal de golpe
            self.store.save_seconds(pos)
            self.saved_at = time.monotonic()
        self.query_one("#seek", SeekBar).set(pos, length or (self.queue[self.current]["duration"] or 0))

    def watchdog(self):
        """Algunos enlaces de YouTube fallan en VLC sin avisar: reintenta una vez y luego salta.
        Devuelve True si cambió de canción."""
        waited = time.monotonic() - self.started_at
        if self.player.started():
            if self.max_pos >= 3:      # mismo límite que _tick: antes de eso aún puede ser un enlace roto
                self.retries = self.failures = 0
            return False
        # Le damos 1 s de gracia: justo tras play() VLC aún puede mostrar el estado anterior.
        if (self.player.failed() and waited > 1) or waited > 12:
            self.song_failed()
            return True
        return False

    def song_failed(self):
        """Reintenta con un enlace nuevo; si sigue fallando, avisa y pasa a la siguiente."""
        if self.retries < MAX_RETRIES:
            self.retries += 1
            self.play_index(self.current, record=False, retry=True)
        else:
            self.retries = 0
            self.notify(self.queue[self.current]["title"], title="No se pudo reproducir",
                        severity="error", markup=False)
            self.failures += 1
            if self.repeat == "all" and self.failures >= len(self.queue):
                self.failures = 0      # falló la cola entera (¿sin internet?): no dar vueltas sin fin
                self.stop_playback("No se pudo reproducir la cola")
            else:
                self.next()

    def animate_eq(self):
        """Ecualizador de adorno: barritas aleatorias mientras suena, planas en pausa."""
        try:
            state = self.query_one("#state", Static)
        except NoMatches:      # la app se está cerrando
            return
        if self.current is None:
            state.update("")
        elif self.loading:
            self.spin += 1
            spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[self.spin % 10]
            state.update(f"[{self.accent}]{spin}[/] [dim]{self.loading_text}[/]")
        elif self.parked is not None:
            state.update("[dim]▁▁▁▁▁  En pausa · espacio para seguir[/]")
        elif self.player.paused():
            state.update("[dim]▁▁▁▁▁  En pausa[/]")
        else:
            bars = "".join(random.choice(EQ_LEVELS) for _ in range(5))
            state.update(f"[{self.accent}]{bars}[/]  Reproduciendo")

    def set_track_info(self, title, artist):
        self.query_one("#title", Static).update(title)
        self.query_one("#artist", Static).update(artist)

    def apply_accent(self, color):
        """Tiñe el reproductor con el color de la carátula, como hace YouTube Music."""
        self.accent = color
        player = self.query_one("#player")
        player.styles.border = ("round", color)
        player.styles.border_title_color = color
        # Transparente: sin relleno, el color de la carátula queda solo en marco, título y barra.
        bg = "ansi_default" if self.transparent else shade(color, 0.14)
        player.styles.background = bg
        # Fondo explícito en cada pieza: con fondo transparente Textual dejaba restos del color anterior.
        for w in self.query("#info, #info Static, #info SeekBar, #controls"):
            w.styles.background = bg
        self.query_one("#title").styles.color = color
        self.query_one("#seek", SeekBar).set(color=color)
        toggle = self.query_one("#btn-toggle")
        toggle.styles.background = color
        toggle.styles.color = readable_on(color)
        self.update_modes()

    def update_modes(self):
        shuffle, repeat = self.query_one("#btn-shuffle"), self.query_one("#btn-repeat")
        shuffle.styles.color = self.accent if self.shuffle else None
        repeat.styles.color = self.accent if self.repeat != "off" else None
        fav = self.current is not None and self.queue[self.current]["id"] in self.favorites
        self.query_one("#btn-fav").styles.color = self.accent if fav else None
        self.query_one("#btn-auto").styles.color = self.accent if self.autoplay else None
        repeat.label = {"off": "Repetir", "all": "Repetir todo", "one": "Repetir una"}[self.repeat]
        vol = self.player.volume()
        n = min(10, round(vol / 10))
        self.query_one("#vol", Static).update(
            f"[{self.accent}]{'▮' * n}[/][dim]{'▯' * (10 - n)}[/] {vol:>3}%")

    def refresh_queue(self):
        table = self.query_one("#queue", DataTable)
        row = table.cursor_row
        table.clear()
        for i, t in enumerate(self.queue):
            mark = "♪" if i == self.current else ("[dim]∞[/]" if t.get("auto") else "")
            if t["id"] in self.favorites:
                mark += "♥"
            table.add_row(mark, Text(t["title"][:28]), fmt_time(t["duration"]))
        table.border_title = f"Cola ({len(self.queue)})"
        if self.queue:
            table.move_cursor(row=min(row, len(self.queue) - 1))
        self.update_modes()
        self.save_session()                       # todo cambio en la cola pasa por aquí

    # -------------------------------------------------------------- cola --
    def choose_next(self, ended=False):
        """Devuelve el índice de la siguiente canción en self.queue, o None para parar.

        ended: la canción terminó sola. "Repetir una" solo aplica en ese caso: si pulsaste
        "siguiente" o el enlace falló, hay que avanzar.
        """
        if ended and self.repeat == "one" and self.current is not None:
            return self.current
        if self.shuffle:
            pending = [i for i in range(len(self.queue)) if i not in self.played]
            if not pending and (self.repeat == "all" or self.current is None):
                self.played.clear()                # vuelta nueva, sin repetir la que acaba de sonar
                pending = [i for i in range(len(self.queue)) if i != self.current]
                pending = pending or list(range(len(self.queue)))
            return random.choice(pending) if pending else None
        nxt = 0 if self.current is None else self.current + 1
        if nxt >= len(self.queue) and self.repeat == "all":
            nxt = 0
        return nxt if nxt < len(self.queue) else None

    def play_index(self, i, record=True, retry=False, start=0.0):
        if i is None or not (0 <= i < len(self.queue)):
            self.stop_playback("Fin de la cola")
            return
        if record and self.current is not None and i != self.current:
            self.history.append(self.current)
        self.current, track = i, self.queue[i]
        self.played.add(i)
        self.max_pos = 0.0
        if not retry:
            self.retries = 0
            self.start_at = start
        self.parked = None
        self.gen += 1
        self.loading = True
        self.loading_text = "Cargando…"
        self.set_track_info(track["title"], track["channel"])
        self.query_one("#seek", SeekBar).set(self.start_at, track["duration"] or 0)
        self.refresh_queue()
        self.load(track, self.gen)
        self.load_cover(track, self.gen)

    def stop_playback(self, message):
        self.gen += 1                  # descarta cargas y búsquedas de parecidas en curso
        self.player.stop()
        self.current, self.loading, self.parked = None, False, None
        self.set_track_info(message, "Pulsa / para buscar música")
        self.query_one("#seek", SeekBar).set(0, 0)
        self.query_one("#cover", Cover).set_image(None)
        self.apply_accent(DEFAULT_ACCENT)
        self.refresh_queue()

    @work(thread=True, group="cover")
    def load_cover(self, track, gen):
        try:
            img = cover_image(track["id"])
            color = accent_color(img)
        except Exception:  # noqa: BLE001 - sin internet o sin miniatura: dejamos el vinilo
            img, color = None, DEFAULT_ACCENT
        if gen == self.gen:
            self.call_from_thread(self.show_cover, img, color)

    def show_cover(self, img, color):
        self.query_one("#cover", Cover).set_image(img)
        self.apply_accent(color)

    @work(thread=True)
    def load(self, track, gen):
        try:
            url, user_agent = stream_url(track["id"])
        except Exception as e:  # noqa: BLE001 - cualquier fallo se muestra como aviso
            self.call_from_thread(self.notify, str(e).splitlines()[0][:120],
                                  title="No se pudo reproducir", severity="error")
            self.loading = False
            return
        with self.lock:
            if gen != self.gen:        # mientras cargaba, ya pediste otra canción
                return
            self.player.play(url, user_agent, self.start_at)
            self.started_at = time.monotonic()
            self.loading = False

    def next(self, ended=False):
        nxt = self.choose_next(ended)
        if nxt is None and self.autoplay and self.current is not None:
            self.continue_with_related(self.queue[self.current])
        else:
            self.play_index(nxt)

    def continue_with_related(self, seed):
        """Se acabó la cola: pedimos a YouTube canciones parecidas a la última."""
        self.player.stop()
        self.loading = True                       # pausa el vigilante mientras buscamos
        self.loading_text = "Buscando canciones parecidas…"
        self.fetch_related(seed, self.gen)

    @work(thread=True, group="related")
    def fetch_related(self, seed, gen):
        try:
            tracks = related(seed["id"])
        except Exception:  # noqa: BLE001 - sin internet o sin Mix: simplemente paramos
            tracks = []
        self.call_from_thread(self.add_related, tracks, gen)

    def add_related(self, tracks, gen):
        if gen != self.gen:                       # mientras buscaba, elegiste otra canción
            return
        nxt = self.choose_next()
        if nxt is not None:                       # encolaste algo mientras buscaba: va primero
            self.play_index(nxt)
            return
        known = {t["id"] for t in self.queue}
        fresh = [t for t in tracks if t["id"] not in known][:10]
        if not fresh:
            self.stop_playback("Fin de la cola")
            return
        first = len(self.queue)
        self.queue.extend(fresh)
        self.notify(f"{len(fresh)} canciones parecidas añadidas a la cola",
                    title="Reproducción automática", timeout=3)
        self.play_index(first)

    def enqueue(self, track, play_now=False):
        self.queue.append(track)
        if play_now or self.current is None:
            self.play_index(len(self.queue) - 1)
        else:
            self.refresh_queue()
            self.notify(track["title"], title="Añadida a la cola", timeout=2, markup=False)

    def remove_from_queue(self, i):
        del self.queue[i]
        shift = lambda j: j - 1 if j > i else j  # noqa: E731
        self.played = {shift(j) for j in self.played if j != i}
        self.history = [shift(j) for j in self.history if j != i]
        if self.current == i:
            self.stop_playback("Nada sonando")
        elif self.current is not None:
            self.current = shift(self.current)
        self.refresh_queue()

    # ------------------------------------------------------------ búsqueda --
    @on(Input.Submitted, "#search")
    def on_search(self, event: Input.Submitted):
        if event.value.strip():
            self.notify(f"Buscando «{event.value.strip()}»…", timeout=2)
            self.do_search(event.value.strip())

    @work(thread=True, exclusive=True, group="search")
    def do_search(self, query):
        try:
            res = search(query)
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.notify, str(e).splitlines()[0][:120],
                                  title="Error en la búsqueda", severity="error")
            return
        self.call_from_thread(self.show_results, res)

    def show_results(self, res, favorites=False):
        self.results, self.showing_favorites = res, favorites
        self.refresh_results()
        table = self.query_one("#results", DataTable)
        table.move_cursor(row=0)
        table.focus()

    def refresh_results(self):
        table = self.query_one("#results", DataTable)
        row = table.cursor_row
        table.clear()
        for t in self.results:
            table.add_row("♥" if t["id"] in self.favorites else "", Text(t["title"][:40]),
                          fmt_time(t["duration"]), Text(t["channel"][:16]))
        name = "Favoritas" if self.showing_favorites else "Resultados"
        table.border_title = f"{name} ({len(self.results)})"
        if self.results:
            table.move_cursor(row=min(row, len(self.results) - 1))

    # ----------------------------------------------------------- favoritas --
    def toggle_favorite(self, track):
        on = track["id"] not in self.favorites
        if not self.store.set_favorite(track, on):
            self.notify("No se pudo guardar el cambio", title="Favoritas", severity="error")
            return
        (self.favorites.add if on else self.favorites.discard)(track["id"])
        if self.showing_favorites:
            self.results = self.store.favorites()
        self.refresh_results()
        self.refresh_queue()
        self.notify(track["title"], title="♥ Añadida a favoritas" if on else "Quitada de favoritas",
                    timeout=2, markup=False)

    def action_favorite(self):
        """La fila elegida en el panel con foco; el botón ♥ marca la que está sonando."""
        for name, tracks in (("#results", self.results), ("#queue", self.queue)):
            table = self.query_one(name, DataTable)
            if self.focused is table and tracks:
                self.toggle_favorite(tracks[table.cursor_row])

    def favorite_current(self):
        if self.current is not None:
            self.toggle_favorite(self.queue[self.current])

    def action_show_favorites(self):
        self.show_results(self.store.favorites(), favorites=True)
        if not self.results:
            self.notify("Marca canciones con la tecla f", title="Aún no tienes favoritas", timeout=3)

    @on(DataTable.RowSelected)
    def on_row(self, event: DataTable.RowSelected):
        if event.data_table.id == "results" and self.results:
            self.enqueue(self.results[event.cursor_row], play_now=True)
        elif event.data_table.id == "queue" and self.queue:
            self.play_index(event.cursor_row)

    # ------------------------------------------------------------ acciones --
    def check_action(self, action, parameters):
        # Mientras escribes en la búsqueda, ←/→ mueven el cursor del texto, no la canción.
        if action == "seek" and isinstance(self.focused, Input):
            return False
        return True

    def action_focus_search(self):
        self.query_one("#search", Input).focus()

    def action_focus_results(self):
        self.query_one("#results", DataTable).focus()

    def action_toggle(self):
        if self.parked is not None:
            self.play_index(self.current, record=False, start=self.parked)
        else:
            self.player.toggle()

    def action_next(self):
        self.next()

    def action_prev(self):
        if self.history:
            self.play_index(self.history.pop(), record=False)
        elif self.parked is not None:
            self.play_index(self.current, record=False)
        else:
            self.player.restart()

    def action_seek(self, delta):
        self.player.seek(delta)

    def action_volume(self, delta):
        self.player.volume(delta)
        self.update_modes()

    def action_shuffle(self):
        self.shuffle = not self.shuffle
        self.played = {self.current} if self.current is not None else set()
        self.update_modes()

    def action_repeat(self):
        self.repeat = {"off": "all", "all": "one", "one": "off"}[self.repeat]
        self.update_modes()

    def action_enqueue(self):
        table = self.query_one("#results", DataTable)
        if self.focused is table and self.results:
            self.enqueue(self.results[table.cursor_row])

    def action_remove(self):
        table = self.query_one("#queue", DataTable)
        if self.focused is table and self.queue:
            self.remove_from_queue(table.cursor_row)

    @on(SeekBar.Seek)
    def on_seek_click(self, msg: SeekBar.Seek):
        length = self.player.position()[1]
        if length:
            self.player.seek_to(msg.fraction * length)

    @on(Button.Pressed)
    def on_button(self, event: Button.Pressed):
        actions = {"btn-prev": self.action_prev, "btn-toggle": self.action_toggle,
                   "btn-next": self.action_next, "btn-fav": self.favorite_current,
                   "btn-shuffle": self.action_shuffle,
                   "btn-repeat": self.action_repeat, "btn-auto": self.action_autoplay,
                   "btn-voldown": lambda: self.action_volume(-5),
                   "btn-volup": lambda: self.action_volume(5)}
        actions[event.button.id]()

    def on_unmount(self):
        self.save_session()            # antes de parar: después ya no se sabe en qué segundo iba
        self.player.stop()
        self.store.close()


if __name__ == "__main__":
    YTM().run()
