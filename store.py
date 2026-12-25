"""Everything the app keeps: one SQLite file on the computer or server that runs it."""
import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from checks import DEFAULTS, same_account, same_number



def data_folder() -> Path:
    """Beside the app, or the computer's temporary folder when that place is read-only."""
    folder = Path(os.environ.get("QLEAR_DATA", Path(__file__).parent / "data"))
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if os.access(folder, os.W_OK):
            return folder
    except OSError:
        pass
    return Path(tempfile.gettempdir())


PATH = data_folder() / "qlear_bank.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cheques (
  id INTEGER PRIMARY KEY AUTOINCREMENT, direction TEXT, file_name TEXT, image BLOB, fingerprint TEXT,
  body TEXT, status TEXT, added_by TEXT, added_at TEXT, sample INTEGER,
  UNIQUE (direction, fingerprint));
CREATE TABLE IF NOT EXISTS notices (
  id INTEGER PRIMARY KEY AUTOINCREMENT, cheque_number TEXT, account_number TEXT, payee_name TEXT,
  amount REAL, cheque_date TEXT, added_by TEXT, added_at TEXT, sample INTEGER);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, who TEXT, role TEXT, cheque TEXT, action TEXT, detail TEXT,
  previous TEXT, seal TEXT);
"""


class Stale(Exception):
    """Someone else already moved this cheque on."""


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def db():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(PATH, timeout=15, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("BEGIN IMMEDIATE")  # one writer at a time, so the log stays one chain
        yield con
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def setup() -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(PATH, timeout=15)
    con.executescript(SCHEMA)
    con.close()


def ref(cheque_id: int) -> str:
    return f"CHQ-{cheque_id:05d}"


# --- activity log -----------------------------------------------------------
def seal_of(previous: str, row: tuple) -> str:
    return hashlib.sha256(json.dumps([previous, *row], ensure_ascii=False).encode()).hexdigest()


def write_log(con, user: dict, action: str, cheque: str = "", detail: str = "") -> None:
    last = con.execute("SELECT seal FROM log ORDER BY id DESC LIMIT 1").fetchone()
    previous = last["seal"] if last else ""
    row = (now(), user["name"], user["role"], cheque, action, detail)
    con.execute("INSERT INTO log (at, who, role, cheque, action, detail, previous, seal) VALUES (?,?,?,?,?,?,?,?)",
                (*row, previous, seal_of(previous, row)))


def log(user: dict, action: str, cheque: str = "", detail: str = "") -> None:
    with db() as con:
        write_log(con, user, action, cheque, detail)


def read_log() -> List[dict]:
    with db() as con:
        return [dict(r) for r in con.execute("SELECT * FROM log ORDER BY id DESC")]


def broken_log_entry() -> Optional[int]:
    """Number of the first entry that no longer matches its seal, or None."""
    previous = ""
    for r in reversed(read_log()):
        row = (r["at"], r["who"], r["role"], r["cheque"], r["action"], r["detail"])
        if r["previous"] != previous or r["seal"] != seal_of(previous, row):
            return r["id"]
        previous = r["seal"]
    return None


# --- settings ---------------------------------------------------------------
def get_settings() -> dict:
    with db() as con:
        saved = {r["name"]: json.loads(r["value"]) for r in con.execute("SELECT * FROM settings")}
    return {**DEFAULTS, **saved}


def save_settings(user: dict, new: dict) -> None:
    if user["role"] != "Supervisor":
        raise PermissionError("Only a supervisor can change the rules.")
    old = get_settings()
    changes = [f"{k}: {old[k]} to {v}" for k, v in new.items() if old[k] != v]
    if not changes:
        return
    with db() as con:
        for k, v in new.items():
            con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, json.dumps(v)))
        write_log(con, user, "Changed the rules", "", "; ".join(changes))


# --- cheques ----------------------------------------------------------------
def unpack(row) -> dict:
    return {**json.loads(row["body"]), "id": row["id"], "ref": ref(row["id"]), "direction": row["direction"],
            "file_name": row["file_name"], "status": row["status"], "added_by": row["added_by"],
            "added_at": row["added_at"], "sample": bool(row["sample"])}


COLUMNS = "id, direction, file_name, body, status, added_by, added_at, sample"


def cheques(status: Optional[str] = None) -> List[dict]:
    with db() as con:
        rows = con.execute(f"SELECT {COLUMNS} FROM cheques" + (" WHERE status = ?" if status else "") + " ORDER BY id",
                           (status,) if status else ()).fetchall()
    return [unpack(r) for r in rows]


def cheque(cheque_id: int) -> Optional[dict]:
    with db() as con:
        row = con.execute(f"SELECT {COLUMNS} FROM cheques WHERE id = ?", (cheque_id,)).fetchone()
    return unpack(row) if row else None


def image(cheque_id: int) -> bytes:
    with db() as con:
        return con.execute("SELECT image FROM cheques WHERE id = ?", (cheque_id,)).fetchone()["image"]


def have_image(direction: str, data: bytes) -> bool:
    with db() as con:
        return con.execute("SELECT 1 FROM cheques WHERE direction = ? AND fingerprint = ?",
                           (direction, hashlib.sha256(data).hexdigest())).fetchone() is not None


def add_cheque(user: dict, direction: str, file_name: str, data: bytes, body: dict, sample: bool = False) -> int:
    if user["role"] != "Officer":
        raise PermissionError("Only an officer can add cheques.")
    with db() as con:
        new_id = con.execute(
            "INSERT INTO cheques (direction, file_name, image, fingerprint, body, status, added_by, added_at, sample) VALUES (?,?,?,?,?,?,?,?,?)",
            (direction, file_name, data, hashlib.sha256(data).hexdigest(), json.dumps(body), "check", user["name"], now(), int(sample)),
        ).lastrowid
        write_log(con, user, "Added cheque", ref(new_id), f"{direction}; read by {body['read_by']}")
    return new_id


def move(user: dict, cheque_id: int, was: str, becomes: str, changes: dict, action: str, detail: str = "") -> None:
    """Change a cheque only if it is still in the state the person saw."""
    with db() as con:
        row = con.execute("SELECT body, status FROM cheques WHERE id = ?", (cheque_id,)).fetchone()
        if row is None or row["status"] != was:
            raise Stale("Someone else has already handled this cheque.")
        body = {**json.loads(row["body"]), **changes}
        con.execute("UPDATE cheques SET body = ?, status = ? WHERE id = ?", (json.dumps(body), becomes, cheque_id))
        write_log(con, user, action, ref(cheque_id), detail)


def duplicates_of(c: dict) -> List[str]:
    """Earlier cheques in the same direction with the same number and account, except ones already returned."""
    f = c["fields"]
    return [o["ref"] for o in cheques()
            if o["id"] < c["id"] and o["direction"] == c["direction"]
            and not (o["status"] == "done" and o.get("decision") == "return")
            and same_number(o["fields"].get("cheque_number"), f.get("cheque_number"))
            and same_account(o["fields"].get("account_number"), f.get("account_number"))]


# --- customer notices -------------------------------------------------------
def add_notices(user: dict, rows: List[dict], sample: bool = False) -> None:
    if user["role"] != "Officer":
        raise PermissionError("Only an officer can add customer notices.")
    with db() as con:
        for r in rows:
            con.execute("INSERT INTO notices (cheque_number, account_number, payee_name, amount, cheque_date, added_by, added_at, sample) VALUES (?,?,?,?,?,?,?,?)",
                        (r["cheque_number"], r["account_number"], r["payee_name"], r["amount"], r["cheque_date"], user["name"], now(), int(sample)))
        write_log(con, user, "Added customer notices", "", f"{len(rows)} added")


def notices() -> List[dict]:
    with db() as con:
        return [dict(r) for r in con.execute("SELECT * FROM notices ORDER BY id DESC")]


def notice_for(c: dict) -> Optional[dict]:
    """The newest notice for this cheque number and account."""
    f = c["fields"]
    return next((n for n in notices() if same_number(n["cheque_number"], f.get("cheque_number"))
                 and same_account(n["account_number"], f.get("account_number"))), None)


def clear_samples(user: dict) -> None:
    """Removes sample cheques and notices only. The log keeps its entries."""
    with db() as con:
        con.execute("DELETE FROM cheques WHERE sample = 1")
        con.execute("DELETE FROM notices WHERE sample = 1")
        write_log(con, user, "Removed sample cheques")


