"""Windows バックエンドのテスト。COM の呼び出しは差し替えるので、Windows 以外でも動く。
既定の出力が無い時（COMError）に落ちないこと、出力と入力を方向で分けることを確かめる。"""
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from audio_backend import windows_wasapi as w  # noqa: E402
from audio_backend.base import BackendError  # noqa: E402


@pytest.fixture()
def endpoints(monkeypatch):
    """端末の一覧を差し替える: 出力 spk と hp、入力 mic。既定の出力は spk、既定の入力は mic。"""
    state = {"render": ["spk", "hp"], "capture": ["mic"], "default_render": "spk", "default_capture": "mic"}
    monkeypatch.setattr(w, "endpoint_ids", lambda flow: list(state["render" if flow == w.E_RENDER else "capture"]))
    monkeypatch.setattr(w, "default_id", lambda flow: state["default_render" if flow == w.E_RENDER
                                                     else "default_capture"])
    monkeypatch.setattr(w, "friendly_names", lambda: {"spk": "Speakers", "hp": "Headphones", "mic": "Mic"})
    endpoint = types.SimpleNamespace(GetMasterVolumeLevelScalar=lambda: 0.6, GetMute=lambda: 0,
                                     SetMasterVolumeLevelScalar=lambda v, ctx: state.update(volume=v),
                                     SetMute=lambda m, ctx: state.update(mute=m))
    monkeypatch.setattr(w.WindowsBackend, "_default_endpoint", lambda self: endpoint)
    return state


def test_output_list_has_only_render_devices(endpoints):
    outputs = w.WindowsBackend().list_outputs()
    assert [d.device_id for d in outputs] == ["spk", "hp"]
    assert outputs[0].is_default and outputs[0].volume == pytest.approx(0.6)


def test_input_list_has_only_capture_devices(endpoints):
    inputs = w.WindowsBackend().list_inputs()
    assert [d.device_id for d in inputs] == ["mic"]
    assert inputs[0].is_default


def test_names_fall_back_to_id(monkeypatch, endpoints):
    monkeypatch.setattr(w, "friendly_names", lambda: {})
    names = {d.device_id: d.name for d in w.WindowsBackend().list_outputs()}
    assert names == {"spk": "spk", "hp": "hp"}


def test_no_default_output_does_not_crash(monkeypatch, endpoints):
    endpoints["default_render"] = None
    outputs = w.WindowsBackend().list_outputs()
    assert [d.is_default for d in outputs] == [False, False]


def test_toggle_default_output_mute(endpoints):
    w.WindowsBackend().toggle_default_output_mute()
    assert endpoints["mute"] == 1


def test_enumeration_failure_is_a_backend_error(monkeypatch):
    def boom(flow):
        raise OSError("device enumerator unavailable")
    monkeypatch.setattr(w, "endpoint_ids", boom)
    with pytest.raises(BackendError):
        w.WindowsBackend().list_outputs()
