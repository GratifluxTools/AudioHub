"""Windows バックエンドのテスト。COM の呼び出しは差し替えるので、Windows 以外でも動く。
機器ごとの音量・ミュート・バランス、方向（出力／入力）の分離、既定が無い時の挙動を確かめる。"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from audio_backend import windows_wasapi as w  # noqa: E402
from audio_backend.base import BackendError  # noqa: E402


class FakeEndpoint:
    """IAudioEndpointVolume の最小の代わり。"""
    def __init__(self, level=0.6, mute=0, channels=None):
        self.level, self.mute = level, mute
        self.channels = list(channels) if channels is not None else [level, level]

    def GetMasterVolumeLevelScalar(self): return self.level
    def GetMute(self): return self.mute
    def SetMasterVolumeLevelScalar(self, v, ctx): self.level = v
    def SetMute(self, m, ctx): self.mute = m
    def GetChannelCount(self): return len(self.channels)
    def GetChannelVolumeLevelScalar(self, ch): return self.channels[ch]
    def SetChannelVolumeLevelScalar(self, ch, v, ctx): self.channels[ch] = v


@pytest.fixture()
def machine(monkeypatch):
    state = {
        "render": ["spk", "hp"], "capture": ["mic"],
        "default_render": "spk", "default_capture": "mic",
        "endpoints": {"spk": FakeEndpoint(0.6), "hp": FakeEndpoint(0.4, channels=(0.4, 0.2)),
                      "mic": FakeEndpoint(0.8)},
    }
    monkeypatch.setattr(w, "endpoint_ids", lambda flow: list(state["render" if flow == w.E_RENDER else "capture"]))
    monkeypatch.setattr(w, "default_id", lambda flow: state["default_render" if flow == w.E_RENDER
                                                     else "default_capture"])
    monkeypatch.setattr(w, "friendly_names", lambda: {"spk": "Speakers", "hp": "USB Headphones", "mic": "Microphone"})
    monkeypatch.setattr(w, "_endpoint_volume", lambda device_id: state["endpoints"][device_id])
    return state


def test_output_list_is_render_only_and_has_levels(machine):
    outputs = {d.device_id: d for d in w.WindowsBackend().list_outputs()}
    assert set(outputs) == {"spk", "hp"}
    assert outputs["spk"].is_default and outputs["spk"].volume == pytest.approx(0.6)
    assert outputs["hp"].balance == pytest.approx(-0.5)  # 右が左の半分
    assert outputs["hp"].connection_type == "wired"


def test_input_list_is_capture_only(machine):
    inputs = w.WindowsBackend().list_inputs()
    assert [d.device_id for d in inputs] == ["mic"]
    assert inputs[0].is_default and inputs[0].volume == pytest.approx(0.8)


def test_volume_mute_balance_work_on_any_output_not_only_default(machine):
    be = w.WindowsBackend()
    be.set_volume("hp", 0.3)
    be.set_mute("hp", True)
    be.set_channel_volumes("hp", 0.0, 0.5)
    assert machine["endpoints"]["hp"].level == pytest.approx(0.3)
    assert machine["endpoints"]["hp"].mute == 1
    assert machine["endpoints"]["hp"].channels == [0.0, 0.5]
    assert machine["endpoints"]["spk"].level == pytest.approx(0.6)  # 既定は変わらない


def test_input_volume_and_mute_work(machine):
    be = w.WindowsBackend()
    be.set_input_volume("mic", 0.25)
    be.set_input_mute("mic", True)
    assert machine["endpoints"]["mic"].level == pytest.approx(0.25)
    assert machine["endpoints"]["mic"].mute == 1


def test_toggle_default_output_and_input_mute(machine):
    be = w.WindowsBackend()
    be.toggle_default_output_mute()
    assert machine["endpoints"]["spk"].mute == 1
    be.toggle_default_input_mute()
    assert machine["endpoints"]["mic"].mute == 1


def test_no_default_output_still_lists_devices(machine):
    machine["default_render"] = None
    outputs = w.WindowsBackend().list_outputs()
    assert [d.device_id for d in outputs] == ["spk", "hp"]
    assert not any(d.is_default for d in outputs)
    with pytest.raises(BackendError):
        w.WindowsBackend().toggle_default_output_mute()


def test_names_fall_back_to_id(monkeypatch, machine):
    monkeypatch.setattr(w, "friendly_names", lambda: {})
    assert {d.name for d in w.WindowsBackend().list_outputs()} == {"spk", "hp"}


def test_device_ids_are_cheap_and_cover_both_directions(machine):
    assert w.WindowsBackend().device_ids() == ("hp", "mic", "spk")


def test_enumeration_failure_is_a_backend_error(monkeypatch, machine):
    def boom(flow):
        raise OSError("device enumerator unavailable")
    monkeypatch.setattr(w, "endpoint_ids", boom)
    with pytest.raises(BackendError):
        w.WindowsBackend().list_outputs()


def test_capabilities_declared():
    be = w.WindowsBackend()
    assert be.supports_device_volume and be.supports_balance and be.supports_input_volume
    assert not be.supports_set_default and not be.supports_links and not be.supports_eq


@pytest.mark.parametrize("name,kind", [
    ("Speakers (Realtek(R) Audio)", "wired"),
    ("USB Headphones", "wired"),
    ("HDMI Output", "wired"),
    ("Headset Earphone (Bluetooth)", "bluetooth"),
    ("Hands-Free AG Audio", "bluetooth"),
    ("CABLE Input (VB-Audio Virtual Cable)", "virtual"),
    ("Voicemeeter Input", "virtual"),
    ("Mystery Device", "unknown"),
])
def test_connection_kind_from_name(name, kind):
    assert w.connection_kind(name) == kind
