import csv
import json
import random
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import settings


def today_iso() -> str:
    tz = ZoneInfo(settings.timezone)
    return datetime.now(tz).strftime("%Y-%m-%d")


def now_iso() -> str:
    tz = ZoneInfo(settings.timezone)
    return datetime.now(tz).isoformat()


def split_prize_pool(total_tokens: int, winner_count: int) -> list[int]:
    """Split total_tokens across 1-3 winners cleanly with zero rounding loss."""
    if winner_count <= 0:
        return []
    if winner_count == 1:
        return [total_tokens]
    if winner_count == 2:
        first = (total_tokens * 60) // 100
        return [first, total_tokens - first]
    first = (total_tokens * 50) // 100
    second = (total_tokens * 30) // 100
    third = total_tokens - first - second
    return [first, second, third]


class _PgRow(dict):
    """Allows both dict['col'] and row[0] positional access like sqlite3.Row."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class _PgCursor:
    def __init__(self, cur, lastrowid: int | None = None) -> None:
        self._cur = cur
        self.lastrowid = lastrowid

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    def fetchone(self):
        row = self._cur.fetchone()
        return _PgRow(row) if isinstance(row, dict) else row

    def fetchall(self):
        rows = self._cur.fetchall()
        return [_PgRow(r) if isinstance(r, dict) else r for r in rows]


class _PgConn:
    def __init__(self, raw_conn, pool=None) -> None:
        self._conn = raw_conn
        self._pool = pool

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self._conn.rollback()
        except Exception:
            pass
        if self._pool is not None:
            self._pool.putconn(self._conn)
        else:
            self._conn.close()

    def _translate(self, sql: str) -> str:
        s = sql.replace("?", "%s")
        # Translate SQLite INSERT OR REPLACE for the 3 simple tables
        if "INSERT OR REPLACE INTO bot_settings" in s:
            s = (
                "INSERT INTO bot_settings (key, value, updated_at) VALUES (%s, %s, %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at"
            )
        elif "INSERT OR REPLACE INTO bot_admins" in s:
            s = (
                "INSERT INTO bot_admins (user_id, added_by, added_at) VALUES (%s, %s, %s) "
                "ON CONFLICT (user_id) DO UPDATE SET added_by = EXCLUDED.added_by, added_at = EXCLUDED.added_at"
            )
        elif "INSERT OR REPLACE INTO active_pins" in s:
            s = (
                "INSERT INTO active_pins (chat_id, message_id, pinned_at) VALUES (%s, %s, %s) "
                "ON CONFLICT (chat_id, message_id) DO UPDATE SET pinned_at = EXCLUDED.pinned_at"
            )
        return s

    def execute(self, sql: str, params=()):
        cur = self._conn.cursor()
        translated = self._translate(sql)
        needs_id = (
            ("INSERT INTO giveaways" in translated or "INSERT INTO pokevee_messages" in translated)
            and "RETURNING" not in translated.upper()
        )
        if needs_id:
            translated = translated.rstrip().rstrip(";") + " RETURNING id"
            cur.execute(translated, params)
            row = cur.fetchone()
            rid = int(row["id"]) if isinstance(row, dict) and "id" in row else (int(row[0]) if row else None)
            return _PgCursor(cur, lastrowid=rid)
        cur.execute(translated, params)
        return _PgCursor(cur)

    def commit(self) -> None:
        self._conn.commit()


class Database:
    def __init__(self, path: str | None = None) -> None:
        db_url = (settings.database_url or "").strip()
        self.use_postgres = db_url.startswith("postgres://") or db_url.startswith("postgresql://")
        self.database_url = db_url if self.use_postgres else None
        self._pool = None
        if self.use_postgres:
            try:
                from psycopg.rows import dict_row
                from psycopg_pool import ConnectionPool

                self._pool = ConnectionPool(
                    self.database_url,
                    min_size=1,
                    max_size=5,
                    kwargs={"row_factory": dict_row},
                    open=True,
                )
            except Exception:
                self._pool = None
        self.path = path or settings.sqlite_path
        if not self.use_postgres and self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _conn(self):
        if self.use_postgres:
            if self._pool is not None:
                return _PgConn(self._pool.getconn(), pool=self._pool)
            import psycopg
            from psycopg.rows import dict_row

            raw = psycopg.connect(self.database_url, row_factory=dict_row)
            return _PgConn(raw)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        if self.use_postgres:
            stmts = [
                """CREATE TABLE IF NOT EXISTS bot_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )""",
                """CREATE TABLE IF NOT EXISTS bot_admins (
                    user_id BIGINT PRIMARY KEY,
                    added_by BIGINT NOT NULL,
                    added_at TEXT NOT NULL
                )""",
                """CREATE TABLE IF NOT EXISTS pokemon_cache (
                    name_key TEXT PRIMARY KEY,
                    dex INTEGER,
                    name TEXT NOT NULL,
                    types_json TEXT NOT NULL,
                    stats_json TEXT NOT NULL,
                    ev_spread TEXT NOT NULL,
                    nature TEXT NOT NULL,
                    role TEXT NOT NULL,
                    moveset_json TEXT NOT NULL DEFAULT '[]',
                    aliases_json TEXT NOT NULL DEFAULT '[]',
                    source TEXT NOT NULL DEFAULT 'seed'
                )""",
                """CREATE TABLE IF NOT EXISTS pokevee_messages (
                    id SERIAL PRIMARY KEY,
                    chat_id BIGINT NOT NULL,
                    msg_id BIGINT,
                    msg_date TEXT NOT NULL,
                    state TEXT NOT NULL,
                    raw_text TEXT NOT NULL,
                    synced INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                )""",
                """CREATE TABLE IF NOT EXISTS synced_moves (
                    name_key TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    move_type TEXT NOT NULL,
                    power INTEGER,
                    accuracy INTEGER,
                    seen_count INTEGER DEFAULT 1,
                    updated_at TEXT NOT NULL
                )""",
                """CREATE TABLE IF NOT EXISTS battle_logs (
                    id SERIAL PRIMARY KEY,
                    chat_id BIGINT NOT NULL,
                    winner TEXT NOT NULL,
                    loser TEXT NOT NULL,
                    prize INTEGER DEFAULT 0,
                    msg_date TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )""",
                """CREATE TABLE IF NOT EXISTS active_pins (
                    chat_id BIGINT NOT NULL,
                    message_id BIGINT NOT NULL,
                    pinned_at TEXT NOT NULL,
                    PRIMARY KEY (chat_id, message_id)
                )""",
                """CREATE TABLE IF NOT EXISTS giveaways (
                    id SERIAL PRIMARY KEY,
                    chat_id BIGINT NOT NULL,
                    created_by BIGINT NOT NULL,
                    total_tokens INTEGER NOT NULL,
                    pokedollars_each INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    closed_at TEXT
                )""",
                """CREATE TABLE IF NOT EXISTS giveaway_entries (
                    giveaway_id INTEGER NOT NULL,
                    user_id BIGINT NOT NULL,
                    username TEXT,
                    full_name TEXT NOT NULL,
                    joined_at TEXT NOT NULL,
                    PRIMARY KEY (giveaway_id, user_id)
                )""",
                """CREATE TABLE IF NOT EXISTS lottery_tickets (
                    giveaway_id INTEGER NOT NULL,
                    ticket_no INTEGER NOT NULL,
                    user_id BIGINT NOT NULL,
                    username TEXT,
                    full_name TEXT NOT NULL,
                    assigned_by BIGINT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (giveaway_id, ticket_no)
                )""",
                """CREATE TABLE IF NOT EXISTS event_fund_ledger (
                    id SERIAL PRIMARY KEY,
                    giveaway_id INTEGER,
                    amount INTEGER NOT NULL,
                    note TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )""",
                """CREATE TABLE IF NOT EXISTS bot_users (
                    user_id BIGINT PRIMARY KEY,
                    username TEXT,
                    full_name TEXT NOT NULL,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL
                )""",
                """CREATE TABLE IF NOT EXISTS bot_chats (
                    chat_id BIGINT PRIMARY KEY,
                    title TEXT,
                    chat_type TEXT NOT NULL,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL
                )""",
            ]
            with self._conn() as conn:
                for stmt in stmts:
                    conn.execute(stmt)
                conn.commit()
                # Safe one-time column migration for existing Postgres giveaways table
                try:
                    conn.execute("ALTER TABLE giveaways RENAME COLUMN pearls_each TO pokedollars_each")
                    conn.commit()
                except Exception:
                    try:
                        conn._conn.rollback()
                    except Exception:
                        pass
                # Safe one-time PK migration for active_pins -> (chat_id, message_id)
                try:
                    conn.execute("ALTER TABLE active_pins DROP CONSTRAINT IF EXISTS active_pins_pkey")
                    conn.execute("ALTER TABLE active_pins ADD PRIMARY KEY (chat_id, message_id)")
                    conn.commit()
                except Exception:
                    try:
                        conn._conn.rollback()
                    except Exception:
                        pass
            return
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS bot_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_admins (
                    user_id INTEGER PRIMARY KEY,
                    added_by INTEGER NOT NULL,
                    added_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pokemon_cache (
                    name_key TEXT PRIMARY KEY,
                    dex INTEGER,
                    name TEXT NOT NULL,
                    types_json TEXT NOT NULL,
                    stats_json TEXT NOT NULL,
                    ev_spread TEXT NOT NULL,
                    nature TEXT NOT NULL,
                    role TEXT NOT NULL,
                    moveset_json TEXT NOT NULL DEFAULT '[]',
                    aliases_json TEXT NOT NULL DEFAULT '[]',
                    source TEXT NOT NULL DEFAULT 'seed'
                );

                CREATE TABLE IF NOT EXISTS pokevee_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    msg_id INTEGER,
                    msg_date TEXT NOT NULL,
                    state TEXT NOT NULL,
                    raw_text TEXT NOT NULL,
                    synced INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS synced_moves (
                    name_key TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    move_type TEXT NOT NULL,
                    power INTEGER,
                    accuracy INTEGER,
                    seen_count INTEGER DEFAULT 1,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS battle_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    winner TEXT NOT NULL,
                    loser TEXT NOT NULL,
                    prize INTEGER DEFAULT 0,
                    msg_date TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS active_pins (
                    chat_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    pinned_at TEXT NOT NULL,
                    PRIMARY KEY (chat_id, message_id)
                );

                CREATE TABLE IF NOT EXISTS giveaways (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    created_by INTEGER NOT NULL,
                    total_tokens INTEGER NOT NULL,
                    pokedollars_each INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    closed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS giveaway_entries (
                    giveaway_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    username TEXT,
                    full_name TEXT NOT NULL,
                    joined_at TEXT NOT NULL,
                    PRIMARY KEY (giveaway_id, user_id)
                );

                CREATE TABLE IF NOT EXISTS lottery_tickets (
                    giveaway_id INTEGER NOT NULL,
                    ticket_no INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    username TEXT,
                    full_name TEXT NOT NULL,
                    assigned_by INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (giveaway_id, ticket_no)
                );

                CREATE TABLE IF NOT EXISTS event_fund_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    giveaway_id INTEGER,
                    amount INTEGER NOT NULL,
                    note TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    full_name TEXT NOT NULL,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_chats (
                    chat_id INTEGER PRIMARY KEY,
                    title TEXT,
                    chat_type TEXT NOT NULL,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL
                );
                """
            )
            conn.commit()

    # ---- Key/Value Settings (logs group, backup group, last backup date) ----
    def get_setting(self, key: str) -> str | None:
        with self._conn() as conn:
            row = conn.execute("SELECT value FROM bot_settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_setting(self, key: str, value: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO bot_settings (key, value, updated_at) VALUES (?, ?, ?)",
                (key, str(value), now_iso()),
            )
            conn.commit()

    def delete_setting(self, key: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM bot_settings WHERE key = ?", (key,))
            conn.commit()

    def get_logs_chat_id(self) -> int | None:
        val = self.get_setting("logs_chat_id")
        return int(val) if val and val.lstrip("-").isdigit() else None

    def get_backup_chat_id(self) -> int | None:
        val = self.get_setting("backup_chat_id")
        return int(val) if val and val.lstrip("-").isdigit() else None

    # ---- Strict Bot Admin Permissions ----
    def is_owner(self, user_id: int) -> bool:
        return user_id == settings.owner_telegram_id

    def is_bot_admin(self, user_id: int) -> bool:
        if self.is_owner(user_id):
            return True
        with self._conn() as conn:
            row = conn.execute("SELECT 1 FROM bot_admins WHERE user_id = ?", (user_id,)).fetchone()
        return row is not None

    def add_admin(self, user_id: int, added_by: int) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO bot_admins (user_id, added_by, added_at) VALUES (?, ?, ?)",
                (user_id, added_by, now_iso()),
            )
            conn.commit()

    def remove_admin(self, user_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM bot_admins WHERE user_id = ?", (user_id,))
            conn.commit()
            return cur.rowcount > 0

    def list_admins(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT user_id, added_by, added_at FROM bot_admins ORDER BY added_at").fetchall()
        return [dict(r) for r in rows]

    # ---- Pokémon Cache ----
    def upsert_pokemon(self, data: dict, source: str = "seed") -> None:
        key = data["name"].strip().lower()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO pokemon_cache
                    (name_key, dex, name, types_json, stats_json, ev_spread, nature, role, moveset_json, aliases_json, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(name_key) DO UPDATE SET
                    dex = excluded.dex,
                    name = excluded.name,
                    types_json = excluded.types_json,
                    stats_json = excluded.stats_json,
                    ev_spread = excluded.ev_spread,
                    nature = excluded.nature,
                    role = excluded.role,
                    aliases_json = excluded.aliases_json,
                    source = excluded.source
                """,
                (
                    key,
                    data.get("dex"),
                    data["name"],
                    json.dumps(data["types"]),
                    json.dumps(data["stats"]),
                    data["ev_spread"],
                    data["nature"],
                    data["role"],
                    json.dumps(data.get("moveset", [])),
                    json.dumps(data.get("aliases", [])),
                    source,
                ),
            )
            conn.commit()

    def load_seed_json(self, seed_path: str | None = None) -> int:
        p = Path(seed_path or settings.seed_json_path)
        if not p.exists():
            return 0
        items = json.loads(p.read_text(encoding="utf-8"))
        for item in items:
            self.upsert_pokemon(item, source="seed")
        return len(items)

    def get_all_pokemon(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM pokemon_cache ORDER BY dex IS NULL, dex, name").fetchall()
        return [self._row_to_pokemon(r) for r in rows]

    def _row_to_pokemon(self, row: sqlite3.Row) -> dict:
        return {
            "dex": row["dex"],
            "name": row["name"],
            "types": json.loads(row["types_json"]),
            "stats": json.loads(row["stats_json"]),
            "ev_spread": row["ev_spread"],
            "nature": row["nature"],
            "role": row["role"],
            "moveset": json.loads(row["moveset_json"]),
            "aliases": json.loads(row["aliases_json"]),
            "source": row["source"],
        }

    # ---- Active Battle Pins (supports multiple simultaneous battles per chat) ----
    def set_active_pin(self, chat_id: int, message_id: int) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO active_pins (chat_id, message_id, pinned_at) VALUES (?, ?, ?)",
                (chat_id, message_id, now_iso()),
            )
            conn.commit()

    def get_active_pin(self, chat_id: int, message_id: int | None = None) -> dict | None:
        with self._conn() as conn:
            if message_id is not None:
                row = conn.execute(
                    "SELECT chat_id, message_id, pinned_at FROM active_pins WHERE chat_id = ? AND message_id = ?",
                    (chat_id, message_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT chat_id, message_id, pinned_at FROM active_pins WHERE chat_id = ? ORDER BY pinned_at DESC LIMIT 1",
                    (chat_id,),
                ).fetchone()
        return dict(row) if row else None

    def clear_active_pin(self, chat_id: int, message_id: int | None = None) -> None:
        with self._conn() as conn:
            if message_id is not None:
                conn.execute("DELETE FROM active_pins WHERE chat_id = ? AND message_id = ?", (chat_id, message_id))
            else:
                conn.execute("DELETE FROM active_pins WHERE chat_id = ?", (chat_id,))
            conn.commit()

    def get_all_active_pins(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT chat_id, message_id, pinned_at FROM active_pins ORDER BY pinned_at ASC").fetchall()
        return [dict(r) for r in rows]

    # ---- @Pokeveebot Sync Logs ----
    def log_pokevee_message(self, chat_id: int, msg_id: int | None, raw_text: str, state: str, msg_date: str | None = None) -> int:
        mdate = msg_date or today_iso()
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO pokevee_messages (chat_id, msg_id, msg_date, state, raw_text, synced, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
                (chat_id, msg_id, mdate, state, raw_text, now_iso()),
            )
            conn.commit()
            return int(cur.lastrowid)

    def upsert_synced_move(self, name: str, move_type: str, power: int | None, accuracy: int | None) -> None:
        key = name.strip().lower()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO synced_moves (name_key, name, move_type, power, accuracy, seen_count, updated_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(name_key) DO UPDATE SET
                    power = COALESCE(excluded.power, synced_moves.power),
                    accuracy = COALESCE(excluded.accuracy, synced_moves.accuracy),
                    seen_count = synced_moves.seen_count + 1,
                    updated_at = excluded.updated_at
                """,
                (key, name, move_type, power, accuracy, now_iso()),
            )
            conn.commit()

    def log_battle_result(self, chat_id: int, winner: str, loser: str, prize: int, msg_date: str | None = None) -> None:
        mdate = msg_date or today_iso()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO battle_logs (chat_id, winner, loser, prize, msg_date, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (chat_id, winner, loser, prize, mdate, now_iso()),
            )
            conn.commit()

    def get_messages_for_sync(self, chat_id: int, only_today: bool) -> list[dict]:
        with self._conn() as conn:
            if only_today:
                rows = conn.execute(
                    "SELECT * FROM pokevee_messages WHERE chat_id = ? AND msg_date = ? ORDER BY id ASC",
                    (chat_id, today_iso()),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM pokevee_messages WHERE chat_id = ? ORDER BY id ASC",
                    (chat_id,),
                ).fetchall()
        return [dict(r) for r in rows]

    def mark_messages_synced(self, ids: list[int]) -> None:
        if not ids:
            return
        placeholders = ",".join("?" for _ in ids)
        with self._conn() as conn:
            conn.execute(f"UPDATE pokevee_messages SET synced = 1 WHERE id IN ({placeholders})", ids)
            conn.commit()

    def get_battle_rankings(self, chat_id: int | None = None, limit: int = 10) -> list[dict]:
        with self._conn() as conn:
            if chat_id is not None:
                wins = conn.execute(
                    "SELECT winner AS player, COUNT(*) AS wins, SUM(prize) AS total_prize FROM battle_logs WHERE chat_id = ? GROUP BY winner",
                    (chat_id,),
                ).fetchall()
                losses = conn.execute(
                    "SELECT loser AS player, COUNT(*) AS losses FROM battle_logs WHERE chat_id = ? GROUP BY loser",
                    (chat_id,),
                ).fetchall()
            else:
                wins = conn.execute(
                    "SELECT winner AS player, COUNT(*) AS wins, SUM(prize) AS total_prize FROM battle_logs GROUP BY winner"
                ).fetchall()
                losses = conn.execute(
                    "SELECT loser AS player, COUNT(*) AS losses FROM battle_logs GROUP BY loser"
                ).fetchall()

        board: dict[str, dict] = {}
        for r in wins:
            board[r["player"]] = {"player": r["player"], "wins": r["wins"], "losses": 0, "prize": r["total_prize"] or 0}
        for r in losses:
            entry = board.setdefault(r["player"], {"player": r["player"], "wins": 0, "losses": 0, "prize": 0})
            entry["losses"] = r["losses"]

        ranked = sorted(board.values(), key=lambda x: (x["wins"], x["prize"], -x["losses"]), reverse=True)
        return ranked[:limit]

    # ---- Token / Pokedollars Giveaway (3 Winners) ----
    def create_giveaway(self, chat_id: int, created_by: int, total_tokens: int, pokedollars_each: int) -> dict:
        with self._conn() as conn:
            # Close any prior active giveaway in the same chat
            conn.execute(
                "UPDATE giveaways SET status = 'closed', closed_at = ? WHERE chat_id = ? AND status = 'active'",
                (now_iso(), chat_id),
            )
            cur = conn.execute(
                "INSERT INTO giveaways (chat_id, created_by, total_tokens, pokedollars_each, status, created_at) VALUES (?, ?, ?, ?, 'active', ?)",
                (chat_id, created_by, max(1, total_tokens), max(1, pokedollars_each), now_iso()),
            )
            gid = int(cur.lastrowid)
            conn.commit()
        return self.get_giveaway_by_id(gid)

    def get_active_giveaway(self, chat_id: int) -> dict | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM giveaways WHERE chat_id = ? AND status = 'active' ORDER BY id DESC LIMIT 1",
                (chat_id,),
            ).fetchone()
        if not row:
            return None
        return self._attach_entry_count(dict(row))

    def get_giveaway_by_id(self, giveaway_id: int) -> dict | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM giveaways WHERE id = ?", (giveaway_id,)).fetchone()
        if not row:
            return None
        return self._attach_entry_count(dict(row))

    def _attach_entry_count(self, g: dict) -> dict:
        with self._conn() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM giveaway_entries WHERE giveaway_id = ?", (g["id"],)).fetchone()[0]
        g["entries_count"] = cnt
        g["total_pokedollars"] = g["total_tokens"] * g["pokedollars_each"]
        return g

    def update_giveaway_tokens(self, giveaway_id: int, new_tokens: int) -> dict | None:
        safe_tokens = max(1, new_tokens)
        with self._conn() as conn:
            conn.execute("UPDATE giveaways SET total_tokens = ? WHERE id = ? AND status = 'active'", (safe_tokens, giveaway_id))
            conn.commit()
        return self.get_giveaway_by_id(giveaway_id)

    def update_giveaway_price(self, giveaway_id: int, new_pokedollars_each: int) -> dict | None:
        safe_price = max(1, new_pokedollars_each)
        with self._conn() as conn:
            conn.execute("UPDATE giveaways SET pokedollars_each = ? WHERE id = ? AND status = 'active'", (safe_price, giveaway_id))
            conn.commit()
        return self.get_giveaway_by_id(giveaway_id)

    def join_giveaway(self, giveaway_id: int, user_id: int, username: str | None, full_name: str) -> tuple[bool, int]:
        with self._conn() as conn:
            g = conn.execute("SELECT status FROM giveaways WHERE id = ?", (giveaway_id,)).fetchone()
            if not g or g["status"] != "active":
                return False, 0
            cur = conn.execute(
                "INSERT OR IGNORE INTO giveaway_entries (giveaway_id, user_id, username, full_name, joined_at) VALUES (?, ?, ?, ?, ?)",
                (giveaway_id, user_id, username, full_name, now_iso()),
            )
            conn.commit()
            cnt = conn.execute("SELECT COUNT(*) FROM giveaway_entries WHERE giveaway_id = ?", (giveaway_id,)).fetchone()[0]
            return cur.rowcount > 0, cnt

    def draw_giveaway_winners(self, giveaway_id: int, max_winners: int = 3) -> dict | None:
        with self._conn() as conn:
            g = conn.execute("SELECT * FROM giveaways WHERE id = ? AND status = 'active'", (giveaway_id,)).fetchone()
            if not g:
                return None
            entries = [
                dict(r)
                for r in conn.execute("SELECT * FROM giveaway_entries WHERE giveaway_id = ?", (giveaway_id,)).fetchall()
            ]
            conn.execute("UPDATE giveaways SET status = 'drawn', closed_at = ? WHERE id = ?", (now_iso(), giveaway_id))
            conn.commit()

        count = min(max_winners, len(entries))
        chosen = random.sample(entries, k=count) if count else []
        shares = split_prize_pool(g["total_tokens"], count)

        winners = []
        for idx, (entry, tokens) in enumerate(zip(chosen, shares), start=1):
            winners.append(
                {
                    "rank": idx,
                    "user_id": entry["user_id"],
                    "username": entry["username"],
                    "full_name": entry["full_name"],
                    "tokens": tokens,
                    "pokedollars": tokens * g["pokedollars_each"],
                }
            )
        return {
            "giveaway_id": giveaway_id,
            "total_tokens": g["total_tokens"],
            "pokedollars_each": g["pokedollars_each"],
            "total_pokedollars": g["total_tokens"] * g["pokedollars_each"],
            "entries_count": len(entries),
            "winners": winners,
        }

    def cancel_giveaway(self, chat_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE giveaways SET status = 'cancelled', closed_at = ? WHERE chat_id = ? AND status = 'active'",
                (now_iso(), chat_id),
            )
            conn.commit()
            return cur.rowcount > 0

    # ---- Funded Numbered Ticket Lottery (90% Prize Pool / 10% Event Fund) ----
    def assign_tickets(
        self,
        giveaway_id: int,
        user_id: int,
        username: str | None,
        full_name: str,
        count: int,
        assigned_by: int,
    ) -> list[int]:
        if count <= 0:
            return []
        with self._conn() as conn:
            g = conn.execute("SELECT total_tokens FROM giveaways WHERE id = ?", (giveaway_id,)).fetchone()
            if not g:
                return []
            total = int(g["total_tokens"])
            row = conn.execute(
                "SELECT COALESCE(MAX(ticket_no), 0) AS max_no FROM lottery_tickets WHERE giveaway_id = ?",
                (giveaway_id,),
            ).fetchone()
            start = int(row["max_no"]) + 1
            remaining = total - (start - 1)
            if remaining <= 0 or count > remaining:
                return []
            assigned = list(range(start, start + count))
            ts = now_iso()
            for tno in assigned:
                conn.execute(
                    """
                    INSERT INTO lottery_tickets (giveaway_id, ticket_no, user_id, username, full_name, assigned_by, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (giveaway_id, tno, user_id, username, full_name, assigned_by, ts),
                )
            conn.commit()
            return assigned

    def get_ticket_summary(self, giveaway_id: int, prize_pct: int = 99) -> dict:
        with self._conn() as conn:
            g = conn.execute("SELECT * FROM giveaways WHERE id = ?", (giveaway_id,)).fetchone()
            if not g:
                return {}
            sold = int(
                conn.execute("SELECT COUNT(*) FROM lottery_tickets WHERE giveaway_id = ?", (giveaway_id,)).fetchone()[0]
            )
            total = int(g["total_tokens"])
            price = int(g["pokedollars_each"])
            collected = sold * price
            prize_pool = (collected * prize_pct) // 100
            fund_cut = collected - prize_pool
            return {
                "giveaway_id": giveaway_id,
                "total_tickets": total,
                "sold": sold,
                "remaining": max(0, total - sold),
                "price_each": price,
                "collected": collected,
                "prize_pct": prize_pct,
                "prize_pool": prize_pool,
                "fund_cut": fund_cut,
            }

    def draw_lottery_winners(self, giveaway_id: int, prize_pct: int = 99) -> dict | None:
        with self._conn() as conn:
            tickets = conn.execute(
                "SELECT ticket_no, user_id, username, full_name FROM lottery_tickets WHERE giveaway_id = ?",
                (giveaway_id,),
            ).fetchall()
            if not tickets:
                return None
            summary = self.get_ticket_summary(giveaway_id, prize_pct=prize_pct)
            pool = list(tickets)
            random.shuffle(pool)
            winners = []
            seen_users: set[int] = set()
            for t in pool:
                uid = int(t["user_id"])
                if uid in seen_users:
                    continue
                seen_users.add(uid)
                winners.append(dict(t))
                if len(winners) >= 3:
                    break
            shares = split_prize_pool(summary["prize_pool"], len(winners))
            results = []
            for idx, (w, amount) in enumerate(zip(winners, shares), 1):
                results.append(
                    {
                        "rank": idx,
                        "ticket_no": w["ticket_no"],
                        "user_id": w["user_id"],
                        "username": w["username"],
                        "full_name": w["full_name"],
                        "amount": amount,
                    }
                )
            conn.execute(
                "UPDATE giveaways SET status = 'drawn', closed_at = ? WHERE id = ?",
                (now_iso(), giveaway_id),
            )
            if summary["fund_cut"] > 0:
                conn.execute(
                    "INSERT INTO event_fund_ledger (giveaway_id, amount, note, created_at) VALUES (?, ?, ?, ?)",
                    (giveaway_id, summary["fund_cut"], f"Lottery #{giveaway_id} ({100 - prize_pct}% Event Fund)", now_iso()),
                )
            conn.commit()
            return {"summary": summary, "winners": results}

    def get_event_fund_balance(self) -> int:
        with self._conn() as conn:
            row = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM event_fund_ledger").fetchone()
        return int(row[0]) if row else 0

    # ---- Bot Analytics (Users & Groups) ----
    def record_user(self, user_id: int, username: str | None, full_name: str) -> None:
        ts = now_iso()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO bot_users (user_id, username, full_name, first_seen, last_seen)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    full_name = excluded.full_name,
                    last_seen = excluded.last_seen
                """,
                (user_id, username, full_name, ts, ts),
            )
            conn.commit()

    def record_chat(self, chat_id: int, title: str | None, chat_type: str) -> None:
        ts = now_iso()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO bot_chats (chat_id, title, chat_type, first_seen, last_seen)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    title = excluded.title,
                    chat_type = excluded.chat_type,
                    last_seen = excluded.last_seen
                """,
                (chat_id, title or "", chat_type, ts, ts),
            )
            conn.commit()

    def get_bot_stats(self) -> dict:
        today = today_iso()
        with self._conn() as conn:
            total_users = int(conn.execute("SELECT COUNT(*) FROM bot_users").fetchone()[0])
            new_today = int(
                conn.execute("SELECT COUNT(*) FROM bot_users WHERE first_seen LIKE ?", (f"{today}%",)).fetchone()[0]
            )
            total_chats = int(conn.execute("SELECT COUNT(*) FROM bot_chats").fetchone()[0])
            total_pokemon = int(conn.execute("SELECT COUNT(*) FROM pokemon_cache").fetchone()[0])
            total_battles = int(conn.execute("SELECT COUNT(*) FROM battle_logs").fetchone()[0])
            total_moves = int(conn.execute("SELECT COUNT(*) FROM synced_moves").fetchone()[0])
            cached_answers = int(
                conn.execute("SELECT COUNT(*) FROM bot_settings WHERE key LIKE ?", ("img_ans:%",)).fetchone()[0]
            )
            total_lotteries = int(conn.execute("SELECT COUNT(*) FROM giveaways").fetchone()[0])
            fund_balance = int(conn.execute("SELECT COALESCE(SUM(amount), 0) FROM event_fund_ledger").fetchone()[0])
        return {
            "total_users": total_users,
            "new_today": new_today,
            "total_chats": total_chats,
            "total_pokemon": total_pokemon,
            "total_battles": total_battles,
            "total_moves": total_moves,
            "cached_answers": cached_answers,
            "total_lotteries": total_lotteries,
            "fund_balance": fund_balance,
        }

    # ---- Export & Daily Backup ----
    def export_all_to_files(self, out_dir: str = "/app/data/exports") -> tuple[Path, Path, Path | None]:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(ZoneInfo(settings.timezone)).strftime("%Y%m%d_%H%M%S")
        json_path = Path(out_dir) / f"pokevee_export_{stamp}.json"
        csv_path = Path(out_dir) / f"pokevee_battles_{stamp}.csv"

        with self._conn() as conn:
            moves = [dict(r) for r in conn.execute("SELECT * FROM synced_moves ORDER BY seen_count DESC").fetchall()]
            battles = [dict(r) for r in conn.execute("SELECT * FROM battle_logs ORDER BY id DESC").fetchall()]
            admins = [dict(r) for r in conn.execute("SELECT * FROM bot_admins").fetchall()]
            msgs_count = conn.execute("SELECT COUNT(*) FROM pokevee_messages").fetchone()[0]
            giveaways = [dict(r) for r in conn.execute("SELECT * FROM giveaways ORDER BY id DESC LIMIT 50").fetchall()]

        payload = {
            "exported_at": now_iso(),
            "total_pokevee_messages": msgs_count,
            "pokemon_cached": len(self.get_all_pokemon()),
            "bot_admins": admins,
            "synced_moves": moves,
            "battle_logs": battles,
            "recent_giveaways": giveaways,
        }
        json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

        with csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["id", "chat_id", "winner", "loser", "prize", "msg_date", "created_at"])
            writer.writeheader()
            writer.writerows(battles)

        db_copy_path: Path | None = None
        if self.path != ":memory:" and Path(self.path).exists():
            db_copy_path = Path(out_dir) / f"pokevee_dex_{stamp}.db"
            shutil.copy2(self.path, db_copy_path)

        return json_path, csv_path, db_copy_path
