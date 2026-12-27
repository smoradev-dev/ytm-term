"""Cola y favoritos guardados en ~/.local/share/ytm-term/library.db (SQLite)."""
import os
import sqlite3
from pathlib import Path

PATH = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "ytm-term" / "library.db"

# Los datos de cada canción viven una sola vez en "tracks"; la cola y los favoritos la señalan por id.
SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
    id       TEXT PRIMARY KEY,
    title    TEXT NOT NULL,
    channel  TEXT NOT NULL,
    duration REAL
);
CREATE TABLE IF NOT EXISTS queue (
    position INTEGER PRIMARY KEY,
    track_id TEXT NOT NULL REFERENCES tracks(id),
    auto     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS favorites (
    track_id TEXT PRIMARY KEY REFERENCES tracks(id),
    added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS session (          -- una sola fila: por dónde ibas
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    current INTEGER,
    seconds REAL NOT NULL DEFAULT 0
);
"""


class Store:
    """Todas las llamadas van desde el hilo principal. Guardar devuelve False si no se pudo."""

    def __init__(self):
        self.persistent = True
        try:
            PATH.parent.mkdir(parents=True, exist_ok=True)
            self.open(PATH)
        except (OSError, sqlite3.Error):   # sin permiso o archivo dañado: solo dura esta sesión
            self.use_memory()

    def use_memory(self):
        self.persistent = False
        self.open(":memory:")

    def open(self, path):
        self.db = sqlite3.connect(path, timeout=1)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)

    def write(self, action):
        try:
            with self.db:                  # transacción: se guarda todo o nada
                action()
            return True
        except sqlite3.Error:
            return False

    def add_tracks(self, tracks):
        self.db.executemany(
            "INSERT INTO tracks VALUES (:id, :title, :channel, :duration) ON CONFLICT(id) DO UPDATE "
            "SET title = excluded.title, channel = excluded.channel, duration = excluded.duration",
            [{k: t[k] for k in ("id", "title", "channel", "duration")} for t in tracks])

    # ------------------------------------------------------------ sesión --
    def save_session(self, queue, current, seconds):
        def action():
            self.add_tracks(queue)
            self.db.execute("DELETE FROM queue")
            self.db.executemany("INSERT INTO queue VALUES (?, ?, ?)",
                                [(i, t["id"], bool(t.get("auto"))) for i, t in enumerate(queue)])
            self.db.execute("INSERT OR REPLACE INTO session VALUES (1, ?, ?)", (current, seconds))
            self.db.execute("DELETE FROM tracks WHERE id NOT IN (SELECT track_id FROM queue) "
                            "AND id NOT IN (SELECT track_id FROM favorites)")
        return self.write(action)

    def save_seconds(self, seconds):
        return self.write(lambda: self.db.execute("UPDATE session SET seconds = ?", (seconds,)))

    def load_session(self):
        """Devuelve (cola, índice actual o None, segundo en que iba)."""
        try:
            rows = self.db.execute("SELECT t.*, q.auto FROM queue q JOIN tracks t ON t.id = q.track_id "
                                   "ORDER BY q.position").fetchall()
            session = self.db.execute("SELECT current, seconds FROM session").fetchone()
        except sqlite3.Error:
            self.use_memory()              # si no se pudo leer, tampoco pisar lo que haya guardado
            return [], None, 0
        queue = [{**dict(r), "auto": bool(r["auto"])} for r in rows]
        if session is None or session["current"] is None or not 0 <= session["current"] < len(queue):
            return queue, None, 0
        return queue, session["current"], session["seconds"]

    # --------------------------------------------------------- favoritos --
    def favorites(self):
        """Las más recientes primero."""
        try:
            return [dict(r) for r in self.db.execute(
                "SELECT t.* FROM favorites f JOIN tracks t ON t.id = f.track_id "
                "ORDER BY f.added_at DESC, f.rowid DESC")]
        except sqlite3.Error:
            return []

    def set_favorite(self, track, on):
        def action():
            if on:
                self.add_tracks([track])
                self.db.execute("INSERT OR IGNORE INTO favorites (track_id) VALUES (?)", (track["id"],))
            else:
                self.db.execute("DELETE FROM favorites WHERE track_id = ?", (track["id"],))
        return self.write(action)

    def close(self):
        self.db.close()
