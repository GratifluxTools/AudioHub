"""出力セット・入力セットの適用を、MemoryBackend で検証する（実機は不要）。"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from audio_backend.base import AppStream, BackendError, MemoryBackend, OutputDevice  # noqa: E402
from db import Database  # noqa: E402
from routing import (SET_SINK_NAME, RouteRegistry, RoutingError, activate_input_set,  # noqa: E402
                     activate_set, channel_volumes, deactivate_input_set, relink_all,
                     restore_session, input_chain_name)


def member(device_id, volume=1.0, muted=False, delay=0.0, balance=0.0):
    return {"device_id": device_id, "volume": volume, "is_muted": muted,
            "delay_ms": delay, "balance": balance}


@pytest.fixture()
def env(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    backend = MemoryBackend(
        devices=[OutputDevice("spk", "Speakers", "wired", volume=0.5),
                 OutputDevice("hp", "Headphones", "wired"),
                 OutputDevice("bt1", "BT Earbuds", "bluetooth"),
                 OutputDevice("bt2", "BT Speaker", "bluetooth")],
        inputs=[OutputDevice("mic", "Microphone", "wired")],
    )
    for d in backend.list_outputs():
        db.upsert_device(d.device_id, "memory", d.connection_type, "output")
    db.upsert_device("mic", "memory", "wired", "input")
    registry = RouteRegistry(backend)
    yield db, backend, registry
    db.close()


def test_single_device_set_sets_default_and_volume(env):
    db, be, reg = env
    sid = db.create_set("作業")
    db.save_set(sid, 0.5, None, [member("spk", 1.0)])
    assert activate_set(db, be, reg, sid) == "spk"
    assert be.default == "spk"
    assert be.devices["spk"].volume == pytest.approx(0.5)
    assert db.active_set_id() == sid


def test_multi_device_set_uses_null_sink_and_links(env):
    db, be, reg = env
    sid = db.create_set("映画")
    db.save_set(sid, 1.0, None, [member("spk"), member("hp")])
    assert activate_set(db, be, reg, sid) == SET_SINK_NAME
    assert SET_SINK_NAME in be.null_sinks
    targets = sorted(sink for _src, sink, _lat in be.links.values())
    assert targets == ["hp", "spk"]
    assert all(src == f"{SET_SINK_NAME}.monitor" for src, _s, _l in be.links.values())


def test_delay_compensation_moves_latency_of_faster_outputs(env):
    db, be, reg = env
    sid = db.create_set("遅延")
    db.save_set(sid, 1.0, None, [member("spk", delay=0), member("bt1", delay=180)])
    activate_set(db, be, reg, sid)
    latency = {sink: lat for _src, sink, lat in be.links.values()}
    assert latency["bt1"] == 20           # 最も遅い出力は基準のまま
    assert latency["spk"] == 200          # 速い出力は 180ms 分待たせて揃える


def test_second_bluetooth_is_refused(env):
    db, be, reg = env
    sid = db.create_set("NG")
    db.save_set(sid, 1.0, None, [member("bt1"), member("bt2")])
    with pytest.raises(RoutingError, match="bluetooth_limit"):
        activate_set(db, be, reg, sid)
    assert be.default is None


def test_missing_device_is_refused(env):
    db, be, reg = env
    db.upsert_device("gone", "memory", "wired")
    sid = db.create_set("欠け")
    db.save_set(sid, 1.0, None, [member("gone")])
    with pytest.raises(RoutingError, match="device_missing"):
        activate_set(db, be, reg, sid)


def test_switching_sets_removes_old_routes(env):
    db, be, reg = env
    multi = db.create_set("多")
    single = db.create_set("単")
    db.save_set(multi, 1.0, None, [member("spk"), member("hp")])
    db.save_set(single, 1.0, None, [member("hp")])
    activate_set(db, be, reg, multi)
    activate_set(db, be, reg, single)
    assert SET_SINK_NAME not in be.null_sinks
    assert be.links == {}
    assert be.default == "hp"


def test_balance_is_applied_to_channels(env):
    db, be, reg = env
    sid = db.create_set("右寄り")
    db.save_set(sid, 1.0, None, [member("hp", volume=0.8, balance=1.0)])
    activate_set(db, be, reg, sid)
    assert be.devices["hp"].balance == pytest.approx(1.0)
    assert be.devices["hp"].volume == pytest.approx(0.8)


def test_mute_is_applied(env):
    db, be, reg = env
    sid = db.create_set("静か")
    db.save_set(sid, 1.0, None, [member("spk", muted=True)])
    activate_set(db, be, reg, sid)
    assert be.devices["spk"].muted is True


def test_channel_volumes_math():
    assert channel_volumes(0.8, 0.0) == pytest.approx((0.8, 0.8))
    left, right = channel_volumes(0.8, 1.0)
    assert left == pytest.approx(0.0) and right == pytest.approx(0.8)
    left, right = channel_volumes(0.5, -0.5)
    assert left == pytest.approx(0.5) and right == pytest.approx(0.25)


# ---------- 入力セット（マイク → 出力） ----------
def test_input_set_monitors_mic_to_output(env):
    db, be, reg = env
    sid = db.create_input_set("配信")
    db.save_input_set(sid, source_id="mic", monitor_target="hp", latency_ms=40)
    result = activate_input_set(db, be, reg, sid)
    assert result["restarted"] is False
    assert list(be.links.values()) == [("mic", "hp", 40)]
    assert db.active_input_set_ids() == [sid]


def test_input_set_with_processing_restarts_and_links_chain_output(env):
    db, be, reg = env
    sid = db.create_input_set("処理あり")
    db.save_input_set(sid, source_id="mic", dsp_enabled=True, gain_db=3.0, highpass_hz=80,
                      monitor_target="spk", latency_ms=30)
    result = activate_input_set(db, be, reg, sid)
    assert result["restarted"] is True
    assert be.restarts == 1
    chain = input_chain_name(sid)
    assert chain in be.chains
    assert result["monitor_source"] == f"{chain}_output"
    assert list(be.links.values()) == [(f"{chain}_output", "spk", 30)]


def test_input_without_source_is_refused(env):
    db, be, reg = env
    sid = db.create_input_set("空")
    with pytest.raises(RoutingError, match="source_missing"):
        activate_input_set(db, be, reg, sid)


def test_deactivate_input_set_removes_link(env):
    db, be, reg = env
    sid = db.create_input_set("止める")
    db.save_input_set(sid, source_id="mic", monitor_target="hp")
    activate_input_set(db, be, reg, sid)
    deactivate_input_set(db, be, reg, sid)
    assert be.links == {}
    assert db.active_input_set_ids() == []


def test_restore_session_relinks_active_sets(env):
    db, be, reg = env
    out = db.create_set("出力")
    db.save_set(out, 1.0, None, [member("hp")])
    activate_set(db, be, reg, out)
    inp = db.create_input_set("入力")
    db.save_input_set(inp, source_id="mic", monitor_target="spk")
    activate_input_set(db, be, reg, inp)
    # 再起動を想定して接続だけ消し、復元で張り直されることを確認する
    be.links.clear()
    be.null_sinks.clear()
    problems = restore_session(db, be, RouteRegistry(be))
    assert problems == []
    assert ("mic", "spk", 30) in be.links.values()
    assert be.default == "hp"


def test_relink_after_restart_skips_excluded_set(env):
    db, be, reg = env
    sid = db.create_input_set("除外")
    db.save_input_set(sid, source_id="mic", monitor_target="hp")
    activate_input_set(db, be, reg, sid)
    be.links.clear()
    relink_all(db, be, RouteRegistry(be), exclude=sid)
    assert be.links == {}


def test_memory_backend_eq_and_streams(env):
    _, be, _ = env
    be.streams["7"] = AppStream("7", "Music", 0.4, False, "spk")
    be.move_stream("7", "hp")
    assert be.streams["7"].sink_id == "hp"
    assert be.apply_eq([], 0.0) == "memory"


def test_apply_input_chain_needs_existing_source():
    be = MemoryBackend()
    with pytest.raises(BackendError):
        be.apply_input_chain("x", "nope", {})
