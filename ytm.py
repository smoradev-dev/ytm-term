#!/usr/bin/env python3
"""ytm-term: un mini YouTube Music para la terminal, con interfaz Textual."""
import random
import threading
import time

from textual import on, work
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Footer, Header, Input, Static

from backend import (Player, accent_color, cover_image, fmt_time, readable_on, search, shade,
                     stream_url)
import config
from widgets import Cover, SeekBar

DEFAULT_ACCENT = "#e5484d"
EQ_LEVELS = "▁▂▃▄▅▆▇█"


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
    #btn-shuffle, #btn-repeat { color: $text-muted; }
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
        Binding("s", "shuffle", "Aleatorio"),
        Binding("r", "repeat", "Repetir"),
        Binding("left", "seek(-10)", "-10s", show=False, priority=True),
        Binding("right", "seek(10)", "+10s", show=False, priority=True),
        Binding("plus,equals_sign", "volume(5)", "Vol+", show=False),
        Binding("minus", "volume(-5)", "Vol-", show=False),
        Binding("t", "transparency", "Transparencia", show=False),
        Binding("escape", "focus_results", show=False),
        Binding("q", "quit", "Salir"),
    ]

    def __init__(self):
        super().__init__()
        self.player = Player()
        self.results, self.queue = [], []
        self.current = None            # índice en self.queue de lo que suena
        self.repeat = "off"            # "off" | "all" | "one"
        self.shuffle = False
        self.played = set()            # índices ya sonados en esta vuelta (útil para shuffle)
        self.history = []              # índices en el orden en que sonaron (para "anterior")
        self.gen = 0                   # evita carreras si saltas de canción rápido
        self.lock = threading.Lock()
        self.accent = DEFAULT_ACCENT
        self.loading = False
        self.spin = 0
        self.options = config.load()
        self.transparent = False
        self.started_at = 0.0          # cuándo le pasamos el enlace a VLC
        self.retried = False           # ya reintentamos esta canción una vez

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
                yield Static("Nada sonando", id="title")
                yield Static("Pulsa / para buscar música", id="artist")
                yield Static(id="state")
                yield Static(id="spacer")
                yield SeekBar(id="seek")
                with Horizontal(id="controls"):
                    yield Ctl("◀◀", id="btn-prev")
                    yield Ctl("▶", id="btn-toggle")
                    yield Ctl("▶▶", id="btn-next")
                    yield Ctl("Aleatorio", id="btn-shuffle")
                    yield Ctl("Repetir", id="btn-repeat")
                    yield Ctl("−", id="btn-voldown")
                    yield Static(id="vol")
                    yield Ctl("+", id="btn-volup")
        yield Footer()

    def on_mount(self):
        res = self.query_one("#results", DataTable)
        res.border_title = "Resultados"
        res.add_columns("Título", "Dur.", "Canal")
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

    # ----------------------------------------------------------- opciones --
    def get_system_commands(self, screen):
        yield from super().get_system_commands(screen)
        estado = "desactivar" if self.transparent else "activar"
        yield SystemCommand("Transparencia", f"Fondo transparente: {estado} (tecla t)",
                            self.action_transparency)

    def action_transparency(self):
        self.set_transparency(not self.transparent)

    def set_transparency(self, on, announce=True):
        self.transparent = on
        # Sin esto Textual convierte "ansi_default" a un color fijo y no se vería el fondo.
        self.ansi_color = on
        self.set_class(on, "-transparent")
        self.apply_accent(self.accent)
        self.options["transparent"] = on
        config.save(self.options)
        if announce:
            self.notify("Se ve el fondo de tu terminal" if on else "Fondo sólido",
                        title=f"Transparencia {'activada' if on else 'desactivada'}", timeout=2)

    def remember_theme(self, theme):
        self.options["theme"] = theme.name
        config.save(self.options)

    # ----------------------------------------------------------- refresco --
    def tick(self):
        if self.player.ended.is_set():
            self.player.ended.clear()
            self.next()
        playing = self.current is not None and not self.loading and not self.player.paused()
        self.query_one("#btn-toggle", Button).label = "‖" if playing else "▶"
        if self.current is None or self.loading:
            return
        if self.watchdog() or self.current is None:
            return
        pos, length = self.player.position()
        self.query_one("#seek", SeekBar).set(pos, length or (self.queue[self.current]["duration"] or 0))

    def watchdog(self):
        """Algunos enlaces de YouTube fallan en VLC sin avisar: reintenta una vez y luego salta.
        Devuelve True si cambió de canción."""
        waited = time.monotonic() - self.started_at
        if self.player.started():
            self.retried = False
            return False
        # Le damos 1 s de gracia: justo tras play() VLC aún puede mostrar el error anterior.
        if (self.player.failed() and waited > 1) or waited > 12:
            if not self.retried:
                self.retried = True
                self.play_index(self.current, record=False, retry=True)
            else:
                self.retried = False
                self.notify(self.queue[self.current]["title"], title="No se pudo reproducir",
                            severity="error")
                self.next()
            return True
        return False

    def animate_eq(self):
        """Ecualizador de adorno: barritas aleatorias mientras suena, planas en pausa."""
        state = self.query_one("#state", Static)
        if self.current is None:
            state.update("")
        elif self.loading:
            self.spin += 1
            spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[self.spin % 10]
            state.update(f"[{self.accent}]{spin}[/] [dim]Cargando…[/]")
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
            table.add_row("♪" if i == self.current else "", t["title"][:28], fmt_time(t["duration"]))
        table.border_title = f"Cola ({len(self.queue)})"
        if self.queue:
            table.move_cursor(row=min(row, len(self.queue) - 1))

    # -------------------------------------------------------------- cola --
    def choose_next(self):
        """Devuelve el índice de la siguiente canción en self.queue, o None para parar.

        Estado disponible: self.queue, self.current, self.repeat ("off"/"all"/"one"),
        self.shuffle (bool) y self.played (set de índices ya sonados en esta vuelta).
        """
        # TODO(human): respetar self.repeat y self.shuffle.
        # De momento: reproducción lineal, se detiene al final de la cola.
        nxt = 0 if self.current is None else self.current + 1
        return nxt if nxt < len(self.queue) else None

    def play_index(self, i, record=True, retry=False):
        if i is None or not (0 <= i < len(self.queue)):
            self.stop_playback("Fin de la cola")
            return
        if record and self.current is not None:
            self.history.append(self.current)
        self.current, track = i, self.queue[i]
        self.played.add(i)
        if not retry:
            self.retried = False
        self.gen += 1
        self.loading = True
        self.set_track_info(track["title"], track["channel"])
        self.query_one("#seek", SeekBar).set(0, track["duration"] or 0)
        self.refresh_queue()
        self.load(track, self.gen)
        self.load_cover(track, self.gen)

    def stop_playback(self, message):
        self.player.stop()
        self.current, self.loading = None, False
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
            url = stream_url(track["id"])
        except Exception as e:  # noqa: BLE001 - cualquier fallo se muestra como aviso
            self.call_from_thread(self.notify, str(e).splitlines()[0][:120],
                                  title="No se pudo reproducir", severity="error")
            self.loading = False
            return
        with self.lock:
            if gen != self.gen:        # mientras cargaba, ya pediste otra canción
                return
            self.player.play(url)
            self.started_at = time.monotonic()
            self.loading = False

    def next(self):
        self.play_index(self.choose_next())

    def enqueue(self, track, play_now=False):
        self.queue.append(track)
        if play_now or self.current is None:
            self.play_index(len(self.queue) - 1)
        else:
            self.refresh_queue()
            self.notify(track["title"], title="Añadida a la cola", timeout=2)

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

    def show_results(self, res):
        self.results = res
        table = self.query_one("#results", DataTable)
        table.clear()
        for t in res:
            table.add_row(t["title"][:40], fmt_time(t["duration"]), t["channel"][:16])
        table.border_title = f"Resultados ({len(res)})"
        table.focus()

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
        self.player.toggle()

    def action_next(self):
        self.next()

    def action_prev(self):
        if self.history:
            self.play_index(self.history.pop(), record=False)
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
                   "btn-next": self.action_next, "btn-shuffle": self.action_shuffle,
                   "btn-repeat": self.action_repeat,
                   "btn-voldown": lambda: self.action_volume(-5),
                   "btn-volup": lambda: self.action_volume(5)}
        actions[event.button.id]()

    def on_unmount(self):
        self.player.stop()


if __name__ == "__main__":
    YTM().run()
