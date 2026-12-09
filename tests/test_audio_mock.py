"""MemoryBackend と PulseAudio 出力の解析を使った、音声まわりのテスト（実機は不要）。"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from audio_backend.base import MemoryBackend, OutputDevice  # noqa: E402
from audio_backend.linux_pulse import parse_pactl_sinks  # noqa: E402
from db import Database  # noqa: E402
from dsp_engine import make_bands  # noqa: E402
from routing import SET_SINK_NAME, RoutingError, activate_set  # noqa: E402


def member(device_id, volume=1.0, muted=False):
    return {"device_id": device_id, "volume": volume, "is_muted": muted, "delay_ms": 0, "balance": 0}


@pytest.fixture()
def env(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    backend = MemoryBackend([
        OutputDevice("spk", "Speakers", "wired", volume=0.5),
        OutputDevice("hp", "Headphones", "wired"),
        OutputDevice("bt1", "BT Earbuds", "bluetooth"),
        OutputDevice("bt2", "BT Speaker", "bluetooth"),
    ])
    for d in backend.list_outputs():
        db.upsert_device(d.device_id, "memory", d.connection_type)
    yield db, backend
    db.close()


def test_single_device_set_sets_default_and_volume(env):
    db, be = env
    sid = db.create_set("作業")
    db.save_set(sid, 0.5, None, [member("spk", 1.0)])
    target = activate_set(db, be, sid)
    assert target == "spk"
    assert be.default == "spk"
    assert be.devices["spk"].volume == pytest.approx(0.5)
    assert db.active_set_id() == sid


def test_multi_device_set_creates_combined_sink(env):
    db, be = env
    sid = db.create_set("映画")
    db.save_set(sid, 1.0, None, [member("spk"), member("hp"), member("bt1")])
    target = activate_set(db, be, sid)
    assert target == SET_SINK_NAME
    assert be.combined[SET_SINK_NAME] == ["spk", "hp", "bt1"]
    assert be.default == SET_SINK_NAME


def test_second_bluetooth_is_refused_and_default_unchanged(env):
    db, be = env
    sid = db.create_set("NG")
    db.save_set(sid, 1.0, None, [member("bt1"), member("bt2")])
    with pytest.raises(RoutingError, match="bluetooth_limit"):
        activate_set(db, be, sid)
    assert be.default is None


def test_missing_device_is_refused(env):
    db, be = env
    db.upsert_device("gone", "memory", "wired")
    sid = db.create_set("欠け")
    db.save_set(sid, 1.0, None, [member("gone")])
    with pytest.raises(RoutingError, match="device_missing"):
        activate_set(db, be, sid)


def test_switching_sets_removes_old_combined_sink(env):
    db, be = env
    multi = db.create_set("多")
    single = db.create_set("単")
    db.save_set(multi, 1.0, None, [member("spk"), member("hp")])
    db.save_set(single, 1.0, None, [member("hp")])
    activate_set(db, be, multi)
    activate_set(db, be, single)
    assert SET_SINK_NAME not in be.combined
    assert be.default == "hp"


def test_mute_state_is_applied(env):
    db, be = env
    sid = db.create_set("静か")
    db.save_set(sid, 1.0, None, [member("spk", 1.0, muted=True)])
    activate_set(db, be, sid)
    assert be.devices["spk"].muted is True


def test_memory_backend_eq_is_stored(env):
    _, be = env
    bands = make_bands([3] * 10)
    assert be.apply_eq(bands, -3.0) == "memory"
    assert be.eq[1] == -3.0


PULSE_SINKS = """[
 {"index": 1, "name": "alsa_output.usb", "description": "USB DAC", "mute": false,
  "volume": {"front-left": {"value": 65536, "value_percent": "100%"},
             "front-right": {"value": 32768, "value_percent": "50%"}},
  "properties": {"device.bus": "usb"}},
 {"index": 2, "name": "bluez_output.AA", "description": "Earbuds", "mute": true,
  "volume": {"front-left": {"value_percent": "40%"}},
  "properties": {"device.bus": "bluetooth"}},
 {"index": 3, "name": "audiohub_set", "description": "set", "volume": {}, "properties": {}}
]"""


def test_parse_pactl_sinks_maps_fields_and_skips_own_sinks():
    devices = parse_pactl_sinks(PULSE_SINKS, default_name="bluez_output.AA")
    assert [d.device_id for d in devices] == ["alsa_output.usb", "bluez_output.AA"]
    usb, bt = devices
    assert usb.volume == pytest.approx(0.75)
    assert usb.connection_type == "wired"
    assert bt.connection_type == "bluetooth"
    assert bt.is_default is True and bt.muted is True


def test_pipewire_eq_writes_conf_file(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from audio_backend.linux_pipewire import LinuxPipeWireBackend
    path = LinuxPipeWireBackend().apply_eq(make_bands([0] * 10), 0.0)
    assert path.endswith(os.path.join("pipewire", "pipewire.conf.d", "audiohub-eq.conf"))
    with open(path, encoding="utf-8") as fh:
        assert "libpipewire-module-filter-chain" in fh.read()
