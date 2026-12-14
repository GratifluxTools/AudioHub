"""SQLite の管理。デバイス別名・出力セット・入力セット・EQ プリセット・自動切替ルールを保存し、バックアップを扱う。"""
import functools
import json
import sqlite3
import threading
from datetime import datetime, timezone

from dsp_engine import auto_preamp, make_bands, validate_bands
from presets import BUILTIN_GAINS

BACKUP_VERSION = 1
INPUT_FIELDS = ("source_id", "dsp_enabled", "gain_db", "highpass_hz", "noise_suppression",
                "eq_preset_id", "monitor_target", "latency_ms")
BOOL_INPUT_FIELDS = ("dsp_enabled", "noise_suppression")

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY,
    os_name TEXT,
    custom_name TEXT NOT NULL DEFAULT '',
    device_type TEXT NOT NULL DEFAULT 'output',
    connection_type TEXT NOT NULL DEFAULT 'unknown',
    icon TEXT NOT NULL DEFAULT '',
    memo TEXT NOT NULL DEFAULT '',
    last_seen TEXT
);
CREATE TABLE IF NOT EXISTS eq_presets (
    preset_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    target_type TEXT NOT NULL DEFAULT 'output',
    bands_json TEXT NOT NULL,
    preamp_db REAL NOT NULL DEFAULT 0,
    is_builtin INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS output_sets (
    set_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    master_volume REAL NOT NULL DEFAULT 1.0,
    eq_preset_id INTEGER REFERENCES eq_presets(preset_id) ON DELETE SET NULL,
    is_active INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS output_set_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id INTEGER NOT NULL REFERENCES output_sets(set_id) ON DELETE CASCADE,
    device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
    volume REAL NOT NULL DEFAULT 1.0,
    is_muted INTEGER NOT NULL DEFAULT 0,
    delay_ms REAL NOT NULL DEFAULT 0,
    balance REAL NOT NULL DEFAULT 0,
    UNIQUE(set_id, device_id)
);
CREATE TABLE IF NOT EXISTS input_sets (
    set_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    source_id TEXT NOT NULL DEFAULT '',
    dsp_enabled INTEGER NOT NULL DEFAULT 0,
    gain_db REAL NOT NULL DEFAULT 0,
    highpass_hz REAL NOT NULL DEFAULT 0,
    noise_suppression INTEGER NOT NULL DEFAULT 0,
    eq_preset_id INTEGER REFERENCES eq_presets(preset_id) ON DELETE SET NULL,
    monitor_target TEXT NOT NULL DEFAULT '',
    latency_ms INTEGER NOT NULL DEFAULT 30,
    is_active INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS automation_rules (
    rule_id INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger_device_id TEXT NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('connect', 'disconnect')),
    target_kind TEXT NOT NULL CHECK (target_kind IN ('output', 'input')),
    target_set_id INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1
);
"""


def _coerce(field, value):
    if field in BOOL_INPUT_FIELDS:
        return int(bool(value))
    if field in ("gain_db", "highpass_hz"):
        return float(value)
    if field == "latency_ms":
        return int(value)
    if field == "eq_preset_id":
        return int(value) if value not in (None, "", 0) else None
    return str(value)


class Database:
    def __init__(self, path: str):
        self._lock = threading.RLock()  # 別スレッドからの呼び出しを一つずつにする
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(SCHEMA)
        self._seed_presets()
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def _seed_presets(self) -> None:
        for name, gains in BUILTIN_GAINS.items():
            bands = make_bands(gains)
            self.conn.execute(
                "INSERT OR IGNORE INTO eq_presets(name, target_type, bands_json, preamp_db, is_builtin) "
                "VALUES (?, 'output', ?, ?, 1)",
                (name, json.dumps(bands), auto_preamp(bands)))

    # ---------- デバイス ----------
    def upsert_device(self, device_id: str, os_name: str, connection_type: str, device_type: str = "output") -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.conn.execute(
            "INSERT INTO devices(device_id, os_name, connection_type, device_type, last_seen) VALUES (?,?,?,?,?) "
            "ON CONFLICT(device_id) DO UPDATE SET os_name=excluded.os_name, "
            "connection_type=excluded.connection_type, device_type=excluded.device_type, last_seen=excluded.last_seen",
            (device_id, os_name, connection_type, device_type, now))
        self.conn.commit()

    def set_device_alias(self, device_id: str, alias: str) -> None:
        self.conn.execute("UPDATE devices SET custom_name=? WHERE device_id=?", (alias.strip(), device_id))
        self.conn.commit()

    def device_aliases(self) -> dict:
        return {r["device_id"]: r["custom_name"]
                for r in self.conn.execute("SELECT device_id, custom_name FROM devices")}

    def connection_types(self) -> dict:
        return {r["device_id"]: r["connection_type"]
                for r in self.conn.execute("SELECT device_id, connection_type FROM devices")}

    # ---------- 出力セット ----------
    def create_set(self, name: str, description: str = "") -> int:
        name = name.strip()
        if not name:
            raise ValueError("name_empty")
        try:
            cur = self.conn.execute("INSERT INTO output_sets(name, description) VALUES (?,?)", (name, description))
            self.conn.commit()
        except sqlite3.IntegrityError as e:
            raise ValueError("name_exists") from e
        return cur.lastrowid

    def list_sets(self) -> list:
        rows = self.conn.execute(
            "SELECT set_id, name, master_volume, eq_preset_id, is_active FROM output_sets ORDER BY name")
        return [dict(r) for r in rows]

    def get_set(self, set_id: int):
        row = self.conn.execute("SELECT * FROM output_sets WHERE set_id=?", (set_id,)).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["members"] = [dict(m) for m in self.conn.execute(
            "SELECT device_id, volume, is_muted, delay_ms, balance FROM output_set_members "
            "WHERE set_id=? ORDER BY id", (set_id,))]
        return data

    def save_set(self, set_id: int, master_volume: float, eq_preset_id, members: list) -> None:
        with self.conn:
            self.conn.execute("UPDATE output_sets SET master_volume=?, eq_preset_id=? WHERE set_id=?",
                              (float(master_volume), eq_preset_id, set_id))
            self.conn.execute("DELETE FROM output_set_members WHERE set_id=?", (set_id,))
            for m in members:
                self.conn.execute(
                    "INSERT INTO output_set_members(set_id, device_id, volume, is_muted, delay_ms, balance) "
                    "VALUES (?,?,?,?,?,?)",
                    (set_id, m["device_id"], float(m["volume"]), int(bool(m.get("is_muted", False))),
                     float(m.get("delay_ms", 0)), float(m.get("balance", 0))))

    def delete_set(self, set_id: int) -> None:
        self.conn.execute("DELETE FROM output_sets WHERE set_id=?", (set_id,))
        self.conn.commit()

    def set_active(self, set_id: int) -> None:
        self.conn.execute("UPDATE output_sets SET is_active = CASE WHEN set_id=? THEN 1 ELSE 0 END", (set_id,))
        self.conn.commit()

    def active_set_id(self):
        row = self.conn.execute("SELECT set_id FROM output_sets WHERE is_active=1").fetchone()
        return row["set_id"] if row else None

    # ---------- 入力セット ----------
    def create_input_set(self, name: str) -> int:
        name = name.strip()
        if not name:
            raise ValueError("name_empty")
        try:
            cur = self.conn.execute("INSERT INTO input_sets(name) VALUES (?)", (name,))
            self.conn.commit()
        except sqlite3.IntegrityError as e:
            raise ValueError("name_exists") from e
        return cur.lastrowid

    def list_input_sets(self) -> list:
        return [dict(r) for r in self.conn.execute(
            "SELECT set_id, name, source_id, is_active FROM input_sets ORDER BY name")]

    def get_input_set(self, set_id: int):
        row = self.conn.execute("SELECT * FROM input_sets WHERE set_id=?", (set_id,)).fetchone()
        if row is None:
            return None
        data = dict(row)
        for f in BOOL_INPUT_FIELDS:
            data[f] = bool(data[f])
        return data

    def save_input_set(self, set_id: int, **fields) -> None:
        unknown = set(fields) - set(INPUT_FIELDS)
        if unknown:
            raise ValueError(f"unknown field: {sorted(unknown)}")
        if not fields:
            return
        assignments = ", ".join(f"{k}=?" for k in fields)
        values = [_coerce(k, v) for k, v in fields.items()]
        self.conn.execute(f"UPDATE input_sets SET {assignments} WHERE set_id=?", (*values, set_id))
        self.conn.commit()

    def delete_input_set(self, set_id: int) -> None:
        self.conn.execute("DELETE FROM input_sets WHERE set_id=?", (set_id,))
        self.conn.commit()

    def set_input_active(self, set_id) -> None:
        """入力セットの有効状態を切り替える。None なら全て無効にする。"""
        self.conn.execute("UPDATE input_sets SET is_active = CASE WHEN set_id=? THEN 1 ELSE 0 END",
                          (set_id if set_id is not None else -1,))
        self.conn.commit()

    def active_input_set_ids(self) -> list:
        return [r["set_id"] for r in self.conn.execute("SELECT set_id FROM input_sets WHERE is_active=1")]

    # ---------- 自動切替ルール ----------
    def list_rules(self) -> list:
        rows = self.conn.execute("SELECT * FROM automation_rules ORDER BY rule_id").fetchall()
        return [dict(r, enabled=bool(r["enabled"])) for r in rows]

    def add_rule(self, trigger_device_id: str, event_type: str, target_kind: str, target_set_id: int) -> int:
        cur = self.conn.execute(
            "INSERT INTO automation_rules(trigger_device_id, event_type, target_kind, target_set_id) VALUES (?,?,?,?)",
            (trigger_device_id, event_type, target_kind, int(target_set_id)))
        self.conn.commit()
        return cur.lastrowid

    def delete_rule(self, rule_id: int) -> None:
        self.conn.execute("DELETE FROM automation_rules WHERE rule_id=?", (rule_id,))
        self.conn.commit()

    def set_rule_enabled(self, rule_id: int, enabled: bool) -> None:
        self.conn.execute("UPDATE automation_rules SET enabled=? WHERE rule_id=?", (int(enabled), rule_id))
        self.conn.commit()

    def delete_rules_for_set(self, kind: str, set_id: int) -> int:
        """セットを削除する時、そのセットを指すルールも消す。"""
        cur = self.conn.execute("DELETE FROM automation_rules WHERE target_kind=? AND target_set_id=?",
                                (kind, set_id))
        self.conn.commit()
        return cur.rowcount

    def upsert_eq_preset(self, name: str, bands: list, preamp_db=None) -> int:
        """同じ名前の（ユーザー作成の）プリセットは上書きする。"""
        name = name.strip()
        if not name:
            raise ValueError("name_empty")
        validate_bands(bands)
        if preamp_db is None:
            preamp_db = auto_preamp(bands)
        if self.conn.execute("SELECT 1 FROM eq_presets WHERE name=? AND is_builtin=1", (name,)).fetchone():
            raise ValueError("name_exists")
        row = self.conn.execute("SELECT preset_id FROM eq_presets WHERE name=? AND is_builtin=0", (name,)).fetchone()
        if row:  # 既存の行を更新する（このプリセットを使っているセットの参照を保つ）
            self.conn.execute("UPDATE eq_presets SET bands_json=?, preamp_db=? WHERE preset_id=?",
                              (json.dumps(bands), float(preamp_db), row["preset_id"]))
            self.conn.commit()
            return row["preset_id"]
        cur = self.conn.execute("INSERT INTO eq_presets(name, bands_json, preamp_db, is_builtin) VALUES (?,?,?,0)",
                                (name, json.dumps(bands), float(preamp_db)))
        self.conn.commit()
        return cur.lastrowid

    # ---------- EQ プリセット ----------
    def list_eq_presets(self) -> list:
        rows = self.conn.execute(
            "SELECT preset_id, name, preamp_db, is_builtin FROM eq_presets ORDER BY is_builtin DESC, name")
        return [dict(r) for r in rows]

    def get_eq_preset(self, preset_id: int):
        r = self.conn.execute("SELECT * FROM eq_presets WHERE preset_id=?", (preset_id,)).fetchone()
        if r is None:
            return None
        return {"preset_id": r["preset_id"], "name": r["name"], "bands": json.loads(r["bands_json"]),
                "preamp_db": r["preamp_db"], "is_builtin": bool(r["is_builtin"])}

    def save_eq_preset(self, name: str, bands: list, preamp_db=None) -> int:
        name = name.strip()
        if not name:
            raise ValueError("name_empty")
        validate_bands(bands)
        if preamp_db is None:
            preamp_db = auto_preamp(bands)
        try:
            cur = self.conn.execute(
                "INSERT INTO eq_presets(name, bands_json, preamp_db, is_builtin) VALUES (?,?,?,0)",
                (name, json.dumps(bands), float(preamp_db)))
            self.conn.commit()
        except sqlite3.IntegrityError as e:
            raise ValueError("name_exists") from e
        return cur.lastrowid

    def delete_eq_preset(self, preset_id: int) -> bool:
        cur = self.conn.execute("DELETE FROM eq_presets WHERE preset_id=? AND is_builtin=0", (preset_id,))
        self.conn.commit()
        return cur.rowcount > 0

    # ---------- バックアップ ----------
    def _preset_name(self, preset_id):
        if not preset_id:
            return None
        p = self.get_eq_preset(preset_id)
        return p["name"] if p else None

    def _id_of(self, table, id_col, name_col, name):
        row = self.conn.execute(f"SELECT {id_col} FROM {table} WHERE {name_col}=?", (name,)).fetchone()
        return row[0] if row else None

    def export_backup(self) -> dict:
        devices = [{"device_id": r["device_id"], "custom_name": r["custom_name"]}
                   for r in self.conn.execute("SELECT device_id, custom_name FROM devices")]
        presets = []
        for p in self.list_eq_presets():
            if not p["is_builtin"]:
                full = self.get_eq_preset(p["preset_id"])
                presets.append({"name": full["name"], "bands": full["bands"], "preamp_db": full["preamp_db"]})
        sets = []
        for s in self.list_sets():
            full = self.get_set(s["set_id"])
            sets.append({"name": full["name"], "master_volume": full["master_volume"],
                         "eq_preset_name": self._preset_name(full["eq_preset_id"]), "members": full["members"]})
        inputs = []
        for s in self.list_input_sets():
            full = self.get_input_set(s["set_id"])
            item = {"name": full["name"], "eq_preset_name": self._preset_name(full["eq_preset_id"])}
            item.update({k: full[k] for k in INPUT_FIELDS if k != "eq_preset_id"})
            inputs.append(item)
        rules = []
        for r in self.list_rules():
            table = "output_sets" if r["target_kind"] == "output" else "input_sets"
            target = self.conn.execute(f"SELECT name FROM {table} WHERE set_id=?", (r["target_set_id"],)).fetchone()
            if target:
                rules.append({"trigger_device_id": r["trigger_device_id"], "event_type": r["event_type"],
                              "target_kind": r["target_kind"], "target_set_name": target["name"],
                              "enabled": r["enabled"]})
        return {"backup_version": BACKUP_VERSION, "devices": devices, "eq_presets": presets,
                "sets": sets, "input_sets": inputs, "rules": rules}

    def import_backup(self, data: dict) -> dict:
        """バックアップを読み込む。同じ名前のセットとプリセットは置き換える。"""
        if not isinstance(data, dict) or data.get("backup_version") != BACKUP_VERSION:
            raise ValueError("backup_version")
        counts = {"devices": 0, "eq_presets": 0, "sets": 0, "input_sets": 0, "rules": 0}
        with self.conn:
            for d in data.get("devices", []):
                self.conn.execute("INSERT OR IGNORE INTO devices(device_id) VALUES (?)", (d["device_id"],))
                self.conn.execute("UPDATE devices SET custom_name=? WHERE device_id=?",
                                  (d.get("custom_name", ""), d["device_id"]))
                counts["devices"] += 1
            for p in data.get("eq_presets", []):
                validate_bands(p["bands"])
                self.conn.execute("DELETE FROM eq_presets WHERE name=? AND is_builtin=0", (p["name"],))
                self.conn.execute(
                    "INSERT INTO eq_presets(name, bands_json, preamp_db, is_builtin) VALUES (?,?,?,0)",
                    (p["name"], json.dumps(p["bands"]), float(p.get("preamp_db", auto_preamp(p["bands"])))))
                counts["eq_presets"] += 1
            for s in data.get("sets", []):
                self.conn.execute("DELETE FROM output_sets WHERE name=?", (s["name"],))
                cur = self.conn.execute(
                    "INSERT INTO output_sets(name, master_volume, eq_preset_id) VALUES (?,?,?)",
                    (s["name"], float(s.get("master_volume", 1.0)),
                     self._id_of("eq_presets", "preset_id", "name", s.get("eq_preset_name"))))
                for m in s.get("members", []):
                    self.conn.execute("INSERT OR IGNORE INTO devices(device_id) VALUES (?)", (m["device_id"],))
                    self.conn.execute(
                        "INSERT INTO output_set_members(set_id, device_id, volume, is_muted, delay_ms, balance) "
                        "VALUES (?,?,?,?,?,?)",
                        (cur.lastrowid, m["device_id"], float(m.get("volume", 1.0)),
                         int(bool(m.get("is_muted", False))), float(m.get("delay_ms", 0)),
                         float(m.get("balance", 0))))
                counts["sets"] += 1
            for s in data.get("input_sets", []):
                self.conn.execute("DELETE FROM input_sets WHERE name=?", (s["name"],))
                values = {k: _coerce(k, s.get(k, 0 if k != "source_id" and k != "monitor_target" else ""))
                          for k in INPUT_FIELDS if k != "eq_preset_id"}
                preset_id = self._id_of("eq_presets", "preset_id", "name", s.get("eq_preset_name"))
                self.conn.execute(
                    "INSERT INTO input_sets(name, source_id, dsp_enabled, gain_db, highpass_hz, noise_suppression, "
                    "eq_preset_id, monitor_target, latency_ms) VALUES (?,?,?,?,?,?,?,?,?)",
                    (s["name"], values["source_id"], values["dsp_enabled"], values["gain_db"],
                     values["highpass_hz"], values["noise_suppression"], preset_id,
                     values["monitor_target"], values["latency_ms"] or 30))
                counts["input_sets"] += 1
            if "rules" in data:
                self.conn.execute("DELETE FROM automation_rules")
                for r in data["rules"]:
                    table = "output_sets" if r["target_kind"] == "output" else "input_sets"
                    set_id = self._id_of(table, "set_id", "name", r["target_set_name"])
                    if set_id is None:
                        continue
                    self.conn.execute(
                        "INSERT INTO automation_rules(trigger_device_id, event_type, target_kind, target_set_id, enabled)"
                        " VALUES (?,?,?,?,?)",
                        (r["trigger_device_id"], r["event_type"], r["target_kind"], set_id,
                         int(bool(r.get("enabled", True)))))
                    counts["rules"] += 1
        return counts


def _locked(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return wrapper


# 公開メソッドはすべて、ロックの下で実行する
for _name, _fn in list(vars(Database).items()):
    if callable(_fn) and not _name.startswith("_") and _name != "close":
        setattr(Database, _name, _locked(_fn))
