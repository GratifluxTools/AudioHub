"""SQLite の管理。デバイス別名・出力セット・EQ プリセットを保存し、バックアップの書き出し・読み込みを行う。"""
import json
import sqlite3
from datetime import datetime, timezone

from dsp_engine import auto_preamp, make_bands, validate_bands
from presets import BUILTIN_GAINS

BACKUP_VERSION = 1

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
"""


class Database:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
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
    def upsert_device(self, device_id: str, os_name: str, connection_type: str) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.conn.execute(
            "INSERT INTO devices(device_id, os_name, connection_type, last_seen) VALUES (?,?,?,?) "
            "ON CONFLICT(device_id) DO UPDATE SET os_name=excluded.os_name, "
            "connection_type=excluded.connection_type, last_seen=excluded.last_seen",
            (device_id, os_name, connection_type, now))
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
        """セットの内容（マスター音量・EQ・メンバー）をまとめて保存する。"""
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
        """ユーザー作成のプリセットだけ削除できる。削除したら True。"""
        cur = self.conn.execute("DELETE FROM eq_presets WHERE preset_id=? AND is_builtin=0", (preset_id,))
        self.conn.commit()
        return cur.rowcount > 0

    # ---------- バックアップ ----------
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
            preset_name = None
            if full["eq_preset_id"]:
                preset_name = self.get_eq_preset(full["eq_preset_id"])["name"]
            sets.append({"name": full["name"], "master_volume": full["master_volume"],
                         "eq_preset_name": preset_name, "members": full["members"]})
        return {"backup_version": BACKUP_VERSION, "devices": devices, "eq_presets": presets, "sets": sets}

    def import_backup(self, data: dict) -> dict:
        """バックアップを読み込む。同じ名前のセットとプリセットは置き換える（追加ではなく上書き）。"""
        if not isinstance(data, dict) or data.get("backup_version") != BACKUP_VERSION:
            raise ValueError("backup_version")
        counts = {"devices": 0, "eq_presets": 0, "sets": 0}
        with self.conn:
            for d in data.get("devices", []):
                self.conn.execute("INSERT OR IGNORE INTO devices(device_id) VALUES (?)", (d["device_id"],))
                self.conn.execute("UPDATE devices SET custom_name=? WHERE device_id=?",
                                  (d.get("custom_name", ""), d["device_id"]))
                counts["devices"] += 1
            for p in data.get("eq_presets", []):
                validate_bands(p["bands"])
                self.conn.execute(
                    "DELETE FROM eq_presets WHERE name=? AND is_builtin=0", (p["name"],))
                self.conn.execute(
                    "INSERT INTO eq_presets(name, bands_json, preamp_db, is_builtin) VALUES (?,?,?,0)",
                    (p["name"], json.dumps(p["bands"]), float(p.get("preamp_db", auto_preamp(p["bands"])))))
                counts["eq_presets"] += 1
            for s in data.get("sets", []):
                self.conn.execute("DELETE FROM output_sets WHERE name=?", (s["name"],))
                preset_id = None
                if s.get("eq_preset_name"):
                    row = self.conn.execute("SELECT preset_id FROM eq_presets WHERE name=?",
                                            (s["eq_preset_name"],)).fetchone()
                    preset_id = row["preset_id"] if row else None
                cur = self.conn.execute(
                    "INSERT INTO output_sets(name, master_volume, eq_preset_id) VALUES (?,?,?)",
                    (s["name"], float(s.get("master_volume", 1.0)), preset_id))
                for m in s.get("members", []):
                    self.conn.execute("INSERT OR IGNORE INTO devices(device_id) VALUES (?)", (m["device_id"],))
                    self.conn.execute(
                        "INSERT INTO output_set_members(set_id, device_id, volume, is_muted, delay_ms, balance) "
                        "VALUES (?,?,?,?,?,?)",
                        (cur.lastrowid, m["device_id"], float(m.get("volume", 1.0)),
                         int(bool(m.get("is_muted", False))), float(m.get("delay_ms", 0)),
                         float(m.get("balance", 0))))
                counts["sets"] += 1
        return counts
