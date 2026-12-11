
import sqlite3


def open_sqlite(db_path: str, *, timeout: int = 15, foreign_keys: bool = False,
                busy_timeout_ms: int | None = None, wal_autocheckpoint: int | None = None,
                cached_statements: int = 256) -> sqlite3.Connection:
    conn = sqlite3.connect(
        db_path,
        timeout=timeout,
        cached_statements=cached_statements,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    if foreign_keys:
        conn.execute("PRAGMA foreign_keys=ON")
    if busy_timeout_ms is not None:
        conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
    if wal_autocheckpoint is not None:
        conn.execute(f"PRAGMA wal_autocheckpoint={int(wal_autocheckpoint)}")
    return conn


class ClosingConnection(sqlite3.Connection):
    """Connectie die bij het verlaten van het buitenste ``with``-blok sluit.

    Een gewone ``sqlite3.Connection`` commit (of rollt terug) in ``__exit__``
    maar blijft open; met ``with self._conn() as conn`` op tientallen plaatsen
    bleven file-handles en page-caches hangen tot de garbage collector ze
    opruimde. Geneste ``with conn:``-blokken blijven werken: alleen het
    buitenste blok sluit.

    Sluiten is opt-in via ``close_on_exit``: de ``_conn()``-fabrieken zetten
    het aan, zodat een losse connectie de gewone sqlite3-semantiek houdt.
    """

    close_on_exit = False
    _with_depth = 0

    def __enter__(self):
        self._with_depth += 1
        return super().__enter__()

    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self._with_depth -= 1
            if self._with_depth <= 0 and self.close_on_exit:
                self.close()

