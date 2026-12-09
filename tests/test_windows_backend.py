"""Windows バックエンドのテスト。pycaw と comtypes は偽物に差し替えるので、Windows 以外でも動く。
既定の再生デバイスが無い時（COMError: Element not found）に落ちないことを確認する。"""
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


class FakeDevice:
    def __init__(self, device_id, name, state="Active"):
        self.id = device_id
        self.FriendlyName = name
        self.state = state


@pytest.fixture()
def fake_pycaw(monkeypatch):
    def install(get_speakers, devices):
        class AudioUtilities:
            GetSpeakers = staticmethod(get_speakers)
            GetAllDevices = staticmethod(lambda: devices)

        class IAudioEndpointVolume:
            _iid_ = None

        pycaw_mod = types.ModuleType("pycaw")
        inner = types.ModuleType("pycaw.pycaw")
        inner.AudioUtilities = AudioUtilities
        inner.IAudioEndpointVolume = IAudioEndpointVolume
        pycaw_mod.pycaw = inner
        comtypes_mod = types.ModuleType("comtypes")
        comtypes_mod.CLSCTX_ALL = 0
        monkeypatch.setitem(sys.modules, "pycaw", pycaw_mod)
        monkeypatch.setitem(sys.modules, "pycaw.pycaw", inner)
        monkeypatch.setitem(sys.modules, "comtypes", comtypes_mod)
    return install


def no_default_speakers():
    # Windows で既定の出力が無い時に実際に出た例外（COMError -2147023728）と同じ状況
    raise OSError(-2147023728, "Element not found.")


def test_no_default_output_does_not_crash(fake_pycaw):
    fake_pycaw(no_default_speakers, [FakeDevice("{usb}", "USB DAC")])
    from audio_backend.windows_wasapi import WindowsBackend
    devices = WindowsBackend().list_outputs()
    assert [d.name for d in devices] == ["USB DAC"]
    assert devices[0].is_default is False


def test_no_default_output_and_no_devices_returns_empty(fake_pycaw):
    fake_pycaw(no_default_speakers, [])
    from audio_backend.windows_wasapi import WindowsBackend
    assert WindowsBackend().list_outputs() == []


def test_set_volume_without_default_reports_backend_error(fake_pycaw):
    from audio_backend.base import BackendError
    fake_pycaw(no_default_speakers, [FakeDevice("{usb}", "USB DAC")])
    from audio_backend.windows_wasapi import WindowsBackend
    with pytest.raises(BackendError):
        WindowsBackend().set_volume("{usb}", 0.5)
