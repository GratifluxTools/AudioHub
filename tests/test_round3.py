"""レビュー（再検証）の指摘を確かめる：再起動後の待機、二重適用の防止、データベースの同時アクセス。"""
import os
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from audio_backend.base import MemoryBackend, OutputDevice  # noqa: E402
from db import Database  # noqa: E402
from dsp_engine import OUT_EQ_SINK, make_bands, output_eq_conf  # noqa: E402
from routing import RouteRegistry, RoutingError, activate_set, relink_all  # noqa: E402
import routing  # noqa: E402


class SlowRestartBackend(MemoryBackend):
    """再起動の後、機器がしばらく現れない（実機で起きる遅れを模擬する）。"""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.hidden_after_restart = {}

    def restart_audio_server(self):
        super().restart_audio_server()
        self.hidden_after_restart = dict(self.devices)
        self.devices = {}

    def list_outputs(self):
        if self.hidden_after_restart and self.restarts:
            # 再起動から一定の回数だけ問い合わせると、機器が戻る
            self._polls = getattr(self, "_polls", 0) + 1
            if self._polls >= 3:
                self.devices = self.hidden_after_restart
                self.hidden_after_restart = {}
        return super().list_outputs()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(routing, "_wait_until", lambda check, timeout: _poll_until(check, 50))
    db = Database(str(tmp_path / "r3.db"))
    be = SlowRestartBackend(devices=[OutputDevice("hp", "Headphones", "wired"),
                                     OutputDevice("spk", "Speakers", "wired")])
    for d in be.list_outputs():
        db.upsert_device(d.device_id, d.name, "wired", "output")
    yield db, be, RouteRegistry(be)
    db.close()


def _poll_until(check, n):
    for _ in range(n):
        if check():
            return True
    return False


def _member(device_id):
    return {"device_id": device_id, "volume": 1.0, "is_muted": False, "delay_ms": 0, "balance": 0}


def test_eq_restart_waits_for_devices_then_links(env):
    db, be, reg = env
    pid = db.save_eq_preset("待つ", make_bands([1] * 10))
    sid = db.create_set("再起動あり")
    db.save_set(sid, 1.0, pid, [_member("hp")])
    result = activate_set(db, be, reg, sid)
    assert result["restarted"] is True
    assert be.default == OUT_EQ_SINK
    assert be.restarts == 1


def test_device_that_never_returns_is_reported(env, monkeypatch):
    db, be, reg = env
    monkeypatch.setattr(routing, "_wait_until", lambda check, timeout: False)
    pid = db.save_eq_preset("戻らない", make_bands([1] * 10))
    sid = db.create_set("戻らない機器")
    db.save_set(sid, 1.0, pid, [_member("hp")])
    with pytest.raises(RoutingError, match="output_not_ready"):
        activate_set(db, be, reg, sid)


def test_relink_without_output_does_not_recreate_output_sink(tmp_path):
    db = Database(str(tmp_path / "x.db"))
    be = MemoryBackend(devices=[OutputDevice("hp", "H", "wired"), OutputDevice("spk", "S", "wired")])
    for d in be.list_outputs():
        db.upsert_device(d.device_id, d.name, "wired", "output")
    sid = db.create_set("多台")
    db.save_set(sid, 1.0, None, [_member("hp"), _member("spk")])
    reg = RouteRegistry(be)
    activate_set(db, be, reg, sid)
    links_before = len(be.links)
    relink_all(db, be, RouteRegistry(be), include_output=False)
    assert len(be.links) == links_before == 2   # 出力の接続は増えない（二重に作らない）
    db.close()


def test_relink_with_output_recreates_once(tmp_path):
    db = Database(str(tmp_path / "y.db"))
    be = MemoryBackend(devices=[OutputDevice("hp", "H", "wired"), OutputDevice("spk", "S", "wired")])
    for d in be.list_outputs():
        db.upsert_device(d.device_id, d.name, "wired", "output")
    sid = db.create_set("多台")
    db.save_set(sid, 1.0, None, [_member("hp"), _member("spk")])
    reg = RouteRegistry(be)
    activate_set(db, be, reg, sid)
    relink_all(db, be, reg, include_output=True)
    assert len(be.links) == 2           # 張り直しても、接続は重複しない
    db.close()


def test_output_eq_playback_is_passive():
    text = output_eq_conf(make_bands([0] * 10), 0.0, "hp")
    playback = text.split("playback.props")[1]
    assert "node.passive = true" in playback


def test_database_survives_concurrent_threads(tmp_path):
    db = Database(str(tmp_path / "conc.db"))
    errors = []

    def writer(n):
        try:
            for i in range(30):
                db.create_set(f"s{n}-{i}")
                db.list_sets()
        except Exception as e:  # 同時アクセスでの例外を集める
            errors.append(e)

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(db.list_sets()) == 120
    db.close()
