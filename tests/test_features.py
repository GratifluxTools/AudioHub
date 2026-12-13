"""設定の生成・解析・導入支援・自動切替・DB の新機能を検証する（実機は不要）。"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from audio_backend.linux_pulse import (parse_pactl_sink_inputs, parse_pactl_sinks,  # noqa: E402
                                       parse_pactl_sources, sink_index_map)
from automation import DeviceWatcher, diff_devices, rules_for_events  # noqa: E402
from db import Database  # noqa: E402
from dsp_engine import (BAND_FREQS, BAND_FREQS_31, input_chain_conf, make_bands,  # noqa: E402
                        resample_gains, find_ladspa_plugin)
import linux_setup as ls  # noqa: E402


# ---------- DSP ----------
def test_resample_gains_maps_to_31_bands():
    bands = make_bands([6, 0, 0, 0, 0, 0, 0, 0, 0, 0])
    gains = resample_gains(bands, BAND_FREQS_31)
    assert len(gains) == 31
    assert gains[0] == 6  # 20Hz は 31Hz のバンドに最も近い


def test_input_chain_has_highpass_gain_and_virtual_output():
    text = input_chain_conf("audiohub_in_1", "alsa_input.mic", {"gain_db": 3.0, "highpass_hz": 80})
    assert "bq_highpass" in text
    assert "linear" in text
    assert 'target.object = "alsa_input.mic"' in text
    assert 'node.name = "audiohub_in_1_output"' in text
    assert "Audio/Source" in text


def test_input_chain_without_highpass_has_no_filter():
    text = input_chain_conf("audiohub_in_2", "mic", {"gain_db": 0})
    assert "bq_highpass" not in text


def test_noise_suppression_requires_plugin():
    with pytest.raises(ValueError, match="rnnoise_missing"):
        input_chain_conf("audiohub_in_3", "mic", {"noise_suppression": True}, rnnoise_path=None)
    text = input_chain_conf("audiohub_in_3", "mic", {"noise_suppression": True},
                            rnnoise_path="/opt/librnnoise_ladspa.so")
    assert "ladspa" in text and "noise_suppressor_mono" in text


def test_input_chain_includes_eq_bands():
    bands = make_bands([1] * 10)
    text = input_chain_conf("audiohub_in_4", "mic", {"eq_bands": bands})
    assert text.count("bq_peaking") == 10


def test_find_ladspa_plugin_missing(tmp_path):
    assert find_ladspa_plugin("nope.so", dirs=[str(tmp_path)]) is None


# ---------- Pulse 出力の解析 ----------
SINKS = json.dumps([
    {"index": 1, "name": "alsa_output.usb", "description": "USB DAC", "mute": False,
     "volume": {"front-left": {"value_percent": "100%"}, "front-right": {"value_percent": "50%"}},
     "properties": {"device.bus": "usb"}},
    {"index": 2, "name": "bluez_output.AA", "description": "Earbuds", "mute": True,
     "volume": {"front-left": {"value_percent": "40%"}, "front-right": {"value_percent": "40%"}},
     "properties": {"device.bus": "bluetooth"}},
    {"index": 3, "name": "audiohub_set", "description": "set", "volume": {}, "properties": {}},
])


def test_parse_sinks_reports_balance_and_skips_own():
    devices = parse_pactl_sinks(SINKS, default_name="bluez_output.AA")
    assert [d.device_id for d in devices] == ["alsa_output.usb", "bluez_output.AA"]
    usb = devices[0]
    assert usb.balance == pytest.approx(-0.5)  # 右が半分なので左寄り
    assert devices[1].is_default and devices[1].muted
    assert devices[1].connection_type == "bluetooth"


SOURCES = json.dumps([
    {"name": "alsa_input.mic", "description": "Headset Mic", "mute": False,
     "volume": {"mono": {"value_percent": "80%"}}, "properties": {}},
    {"name": "alsa_output.usb.monitor", "description": "Monitor", "monitor_of_sink": "alsa_output.usb",
     "volume": {}, "properties": {}},
])


def test_parse_sources_skips_monitors():
    inputs = parse_pactl_sources(SOURCES, default_name="alsa_input.mic")
    assert [d.device_id for d in inputs] == ["alsa_input.mic"]
    assert inputs[0].is_default and inputs[0].volume == pytest.approx(0.8)


SINK_INPUTS = json.dumps([
    {"index": 10, "sink": 1, "mute": False, "volume": {"front-left": {"value_percent": "70%"}},
     "properties": {"application.name": "Firefox"}},
    {"index": 11, "sink": 1, "mute": False, "volume": {}, "properties": {"application.name": "module-loopback"}},
])


def test_parse_sink_inputs_maps_sink_name_and_hides_internal():
    names = sink_index_map(json.loads(SINKS))
    streams = parse_pactl_sink_inputs(SINK_INPUTS, names)
    assert len(streams) == 1
    assert streams[0].app_name == "Firefox"
    assert streams[0].sink_id == "alsa_output.usb"
    assert streams[0].volume == pytest.approx(0.7)


# ---------- 導入支援 ----------
OS_RELEASE = '''NAME="Ubuntu"
ID=ubuntu
ID_LIKE=debian
VERSION_ID="24.04"
'''


def test_family_from_os_release():
    assert ls.family_from_os_release(ls.parse_os_release(OS_RELEASE)) == "apt"
    assert ls.family_from_os_release({"ID": "fedora"}) == "dnf"
    assert ls.family_from_os_release({"ID": "arch"}) == "pacman"
    assert ls.family_from_os_release({"ID": "opensuse-tumbleweed", "ID_LIKE": "suse"}) == "zypper"
    assert ls.family_from_os_release({"ID": "unknown-distro"}) is None


def test_recommend_follows_running_server():
    assert ls.recommend("pulseaudio")[0] == "pulseaudio"
    assert ls.recommend("pipewire")[0] == "pipewire"
    assert ls.recommend(None)[0] == "pipewire"


def test_recommended_option_comes_first():
    keys = [o.key for o in ls.ordered_options("pulseaudio")]
    assert keys[0] == "pulseaudio"


def test_parse_pactl_server_name():
    assert ls.parse_pactl_server("Server Name: PulseAudio (on PipeWire 1.0.5)\n") == "pipewire"
    assert ls.parse_pactl_server("Server Name: pulseaudio\n") == "pulseaudio"
    assert ls.parse_pactl_server("nothing") is None


def test_parse_apt_simulation_download_and_install():
    text = ("Need to get 4,321 kB of archives.\n"
            "After this operation, 12.5 MB of additional disk space will be used.\n")
    dl, inst = ls.parse_apt_simulation(text)
    assert dl == 4321 * 1000
    assert inst == 12_500_000


def test_parse_apt_freed_space_is_negative():
    _, inst = ls.parse_apt_simulation("After this operation, 2 MB disk space will be freed.\n")
    assert inst == -2_000_000


def test_parse_dnf_and_zypper():
    assert ls.parse_dnf_summary("Total download size: 12 M\nInstalled size: 40 M\n") == (12 * 1024 ** 2, 40 * 1024 ** 2)
    dl, inst = ls.parse_zypper_dry_run("Overall download size: 10.0 MiB\n"
                                       "After the operation, additional 45.0 MiB will be used.\n")
    assert dl == 10 * 1024 ** 2 and inst == 45 * 1024 ** 2


def test_parse_pacman_sums_packages():
    text = ("Download Size   : 1.00 MiB\nInstalled Size  : 3.00 MiB\n\n"
            "Download Size   : 2.00 MiB\nInstalled Size  : 4.00 MiB\n")
    dl, inst = ls.parse_pacman_info(text)
    assert dl == 3 * 1024 ** 2 and inst == 7 * 1024 ** 2


def test_estimate_sizes_uses_runner():
    fake = lambda argv, timeout=120: "Need to get 1 kB of archives.\nAfter this operation, 2 kB of additional disk space will be used."
    assert ls.estimate_sizes("apt", ["pipewire"], runner=fake) == (1000, 2000)
    assert ls.estimate_sizes("apt", ["x"], runner=lambda argv, timeout=120: "") is None


def test_format_bytes():
    assert ls.format_bytes(None) == "不明"
    assert ls.format_bytes(950_000) == "950 kB"
    assert ls.format_bytes(12_345_678) == "12.3 MB"


def test_install_shell_and_elevation():
    line = ls.install_shell("apt", ["pipewire", "wireplumber"])
    assert "apt-get update" in line and "install -y pipewire wireplumber" in line
    assert ls.install_shell("pacman", ["pipewire"]).startswith("pacman -Sy")
    assert ls.elevated_argv(line) is None or ls.elevated_argv(line)[0] == "pkexec"


def test_each_option_has_packages_for_every_family():
    for opt in ls.SETUP_OPTIONS:
        assert set(opt.packages) == {"apt", "dnf", "pacman", "zypper"}


# ---------- 自動切替 ----------
def test_diff_devices_first_read_is_silent():
    assert diff_devices(None, {"a"}) == []


def test_diff_devices_connect_and_disconnect():
    events = diff_devices({"a", "b"}, {"b", "c"})
    assert ("connect", "c") in events and ("disconnect", "a") in events


def test_device_watcher_and_rules():
    w = DeviceWatcher()
    w.update(["usb"])
    events = w.update(["usb", "bt"])
    rules = [{"trigger_device_id": "bt", "event_type": "connect", "enabled": True, "target_set_id": 1},
             {"trigger_device_id": "bt", "event_type": "disconnect", "enabled": True, "target_set_id": 2},
             {"trigger_device_id": "bt", "event_type": "connect", "enabled": False, "target_set_id": 3}]
    matched = rules_for_events(rules, events)
    assert [r["target_set_id"] for r in matched] == [1]


# ---------- DB（入力セット・ルール・バックアップ） ----------
@pytest.fixture()
def db(tmp_path):
    database = Database(str(tmp_path / "f.db"))
    yield database
    database.close()


def test_input_set_crud_and_types(db):
    sid = db.create_input_set("配信")
    db.save_input_set(sid, source_id="mic", dsp_enabled=True, gain_db=2.5, highpass_hz=60,
                      noise_suppression=True, monitor_target="spk", latency_ms=25)
    data = db.get_input_set(sid)
    assert data["dsp_enabled"] is True and data["noise_suppression"] is True
    assert data["gain_db"] == 2.5 and data["latency_ms"] == 25
    with pytest.raises(ValueError):
        db.save_input_set(sid, bogus=1)
    db.delete_input_set(sid)
    assert db.get_input_set(sid) is None


def test_input_set_active_is_exclusive(db):
    a = db.create_input_set("A")
    b = db.create_input_set("B")
    db.set_input_active(a)
    db.set_input_active(b)
    assert db.active_input_set_ids() == [b]
    db.set_input_active(None)
    assert db.active_input_set_ids() == []


def test_rules_crud(db):
    sid = db.create_set("出力")
    rid = db.add_rule("bt", "connect", "output", sid)
    assert db.list_rules()[0]["rule_id"] == rid
    db.delete_rule(rid)
    assert db.list_rules() == []


def test_backup_includes_input_sets_and_rules(tmp_path):
    src = Database(str(tmp_path / "src.db"))
    src.upsert_device("hp", "memory", "wired")
    out = src.create_set("出力")
    src.save_set(out, 1.0, None, [{"device_id": "hp", "volume": 1.0, "is_muted": False}])
    inp = src.create_input_set("入力")
    src.save_input_set(inp, source_id="mic", monitor_target="hp", dsp_enabled=True, gain_db=1.5)
    src.add_rule("hp", "connect", "input", inp)
    backup = json.loads(json.dumps(src.export_backup()))
    src.close()

    dst = Database(str(tmp_path / "dst.db"))
    counts = dst.import_backup(backup)
    assert counts["input_sets"] == 1 and counts["rules"] == 1
    restored = dst.get_input_set(dst.list_input_sets()[0]["set_id"])
    assert restored["gain_db"] == 1.5 and restored["dsp_enabled"] is True
    rule = dst.list_rules()[0]
    assert rule["target_kind"] == "input"
    dst.close()


def test_resample_and_bands_constants():
    assert len(BAND_FREQS) == 10 and len(BAND_FREQS_31) == 31
