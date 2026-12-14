"""レビューで指摘された不具合の修正を確かめる（実機は不要）。"""
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from audio_backend.linux_pulse import _volume_and_balance, check_pactl_version, pactl_major_version  # noqa: E402
from audio_backend.base import BackendError  # noqa: E402
import linux_setup as ls  # noqa: E402
from dsp_engine import input_chain_conf, make_bands, output_eq_conf  # noqa: E402
from ui.automation_tab import valid_hotkey  # noqa: E402


# ---- PipeWire 入力処理：マイクの受け口は Audio/Sink ではなく passive ----
def test_input_capture_is_passive_not_a_sink():
    text = input_chain_conf("audiohub_in_1", "alsa_input.mic", {"gain_db": 1})
    capture = text.split("capture.props")[1].split("playback.props")[0]
    assert "Audio/Sink" not in capture
    assert "node.passive = true" in capture
    assert 'target.object = "alsa_input.mic"' in capture
    assert "audio.position = [ MONO ]" in text


def test_rnnoise_uses_input_output_ports_and_48k():
    text = input_chain_conf("audiohub_in_2", "mic", {"noise_suppression": True},
                            rnnoise_path="/usr/lib/ladspa/librnnoise_ladspa.so")
    assert 'input = "ns:Input"' in text
    assert "audio.rate = 48000" in text


def test_rnnoise_chain_links_use_correct_ports():
    text = input_chain_conf("audiohub_in_3", "mic", {"gain_db": 2, "noise_suppression": True},
                            rnnoise_path="/x/librnnoise_ladspa.so")
    assert '{ output = "gain:Out" input = "ns:Input" }' in text
    assert 'outputs = [ "ns:Output" ]' in text


# ---- 出力 EQ：ステレオ ----
def test_output_eq_is_stereo_with_positions():
    text = output_eq_conf(make_bands([0] * 10), 0.0, "hp")
    assert "audio.channels = 2" in text and "audio.position = [ FL, FR ]" in text
    assert 'inputs = [ "preamp_l:In", "preamp_r:In" ]' in text


# ---- 音量の読み取り（片側に寄せても半分にならない） ----
def test_balance_read_does_not_halve_volume():
    volume, balance = _volume_and_balance({"front-left": {"value_percent": "100%"},
                                           "front-right": {"value_percent": "50%"}})
    assert volume == pytest.approx(1.0)
    assert balance == pytest.approx(-0.5)


def test_mono_volume_read():
    volume, balance = _volume_and_balance({"mono": {"value_percent": "70%"}})
    assert volume == pytest.approx(0.7) and balance == 0.0


# ---- pactl の版数（古い版は案内する） ----
def test_pactl_version_parse():
    assert pactl_major_version("pactl 16.1\n") == 16
    assert pactl_major_version("pactl 14.2") == 14


def test_old_pactl_is_refused(monkeypatch):
    import audio_backend.linux_pulse as lp
    monkeypatch.setattr(lp, "run_pactl", lambda *a: "pactl 14.2")
    monkeypatch.setattr(lp, "_checked_version", [])
    with pytest.raises(BackendError, match="古く"):
        check_pactl_version()


# ---- 日本語ロケールでも英語の出力を解析できるように（LC_ALL=C を渡す） ----
def test_setup_commands_run_with_c_locale(monkeypatch):
    seen = {}

    def fake_run(argv, **kwargs):
        seen["env"] = kwargs.get("env", {})
        return types.SimpleNamespace(stdout="", stderr="")

    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    ls._run(["apt-get", "-s", "install", "pipewire"])
    assert seen["env"].get("LC_ALL") == "C"


# ---- バックエンドの選び方：稼働中のサーバーで決める ----
def test_backend_follows_running_pipewire(monkeypatch):
    import audio_backend as ab
    monkeypatch.setattr(ab.sys, "platform", "linux")
    monkeypatch.setattr(ab.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr("linux_setup.detect_running_server", lambda: "pipewire")
    assert ab.create_backend().name == "pipewire"


def test_backend_uses_pulse_when_pulseaudio_runs_even_with_pw_cli(monkeypatch):
    import audio_backend as ab
    monkeypatch.setattr(ab.sys, "platform", "linux")
    monkeypatch.setattr(ab.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr("linux_setup.detect_running_server", lambda: "pulseaudio")
    assert ab.create_backend().name == "pulse"


# ---- 自動化のホットキー書式 ----
@pytest.mark.parametrize("combo", ["<ctrl>+<alt>+1", "<shift>+a", "<f5>", "<ctrl>+<shift>+<f12>"])
def test_valid_hotkeys(combo):
    assert valid_hotkey(combo)


@pytest.mark.parametrize("combo", ["Ctrl+Alt+1", "ctrl+alt+1", "", "<ctrl>+", "<<ctrl>>+a"])
def test_invalid_hotkeys(combo):
    assert not valid_hotkey(combo)


# ---- Windows：出力一覧にマイクを混ぜない、名前が無くても落ちない ----
class _Dev:
    def __init__(self, id, name, flow, state="Active"):
        self.id = id
        self.FriendlyName = name
        self.flow = flow
        self.state = state


def test_windows_output_list_excludes_capture(monkeypatch):
    from audio_backend import windows_wasapi as w
    devices = [_Dev("spk", "Speakers", "eRender"), _Dev("mic", "Microphone", "eCapture"),
               _Dev("x", None, "eRender")]
    monkeypatch.setattr(w, "_pycaw", lambda: (types.SimpleNamespace(GetAllDevices=lambda: devices), None))
    be = w.WindowsBackend()
    monkeypatch.setattr(be, "_default_id", lambda: "spk")
    monkeypatch.setattr(be, "_endpoint", lambda: types.SimpleNamespace(
        GetMasterVolumeLevelScalar=lambda: 0.5, GetMute=lambda: 0))
    outputs = be.list_outputs()
    assert [d.device_id for d in outputs] == ["spk", "x"]
    assert outputs[1].name == "x"  # 名前が無い時は ID で代用


def test_windows_inputs_only_capture(monkeypatch):
    from audio_backend import windows_wasapi as w
    devices = [_Dev("spk", "Speakers", "eRender"), _Dev("mic", "Microphone", "eCapture")]
    monkeypatch.setattr(w, "_pycaw", lambda: (types.SimpleNamespace(
        GetAllDevices=lambda: devices,
        GetMicrophone=lambda: types.SimpleNamespace(GetId=lambda: "mic")), None))
    inputs = w.WindowsBackend().list_inputs()
    assert [d.device_id for d in inputs] == ["mic"] and inputs[0].is_default


# ---- 関連の削除：セットを消したら、そのセットを指すルールも消える ----
def test_deleting_rules_for_set(tmp_path):
    from db import Database
    db = Database(str(tmp_path / "r.db"))
    sid = db.create_set("消す")
    db.add_rule("hp", "connect", "output", sid)
    db.add_rule("hp", "disconnect", "output", sid + 99)
    assert db.delete_rules_for_set("output", sid) == 1
    assert len(db.list_rules()) == 1
    db.close()


def test_rule_enable_toggle(tmp_path):
    from db import Database
    db = Database(str(tmp_path / "t.db"))
    sid = db.create_set("ON/OFF")
    rid = db.add_rule("hp", "connect", "output", sid)
    db.set_rule_enabled(rid, False)
    assert db.list_rules()[0]["enabled"] is False
    db.close()


def test_eq_preset_upsert_keeps_set_reference(tmp_path):
    from db import Database
    from dsp_engine import make_bands
    db = Database(str(tmp_path / "e.db"))
    pid = db.upsert_eq_preset("音楽", make_bands([1] * 10))
    sid = db.create_set("参照")
    db.save_set(sid, 1.0, pid, [])
    pid2 = db.upsert_eq_preset("音楽", make_bands([2] * 10))
    assert pid2 == pid                                   # 同じ行を更新する
    assert db.get_set(sid)["eq_preset_id"] == pid        # セットの参照は切れない
    assert db.get_eq_preset(pid)["bands"][0]["gain"] == 2.0
    db.close()


def test_autostart_desktop_file(tmp_path, monkeypatch):
    import autostart
    monkeypatch.setattr(autostart.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    autostart.set_enabled(True)
    assert autostart.is_enabled()
    text = open(os.path.join(str(tmp_path), "autostart", "audiohub.desktop"), encoding="utf-8").read()
    assert "[Desktop Entry]" in text and "Exec=" in text
    autostart.set_enabled(False)
    assert not autostart.is_enabled()
