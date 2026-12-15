"""再検証（UX・Windows 対応）の指摘を確かめる：キー入力の変換、能力に応じた分岐、入力の待機。"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from audio_backend.base import AudioBackend, BackendError, MemoryBackend, OutputDevice, Unsupported  # noqa: E402
from db import Database  # noqa: E402
from dsp_engine import BAND_FREQS_31, Q_31, detect_mode, make_bands  # noqa: E402
from hotkey_syntax import qt_sequence_to_pynput, valid_hotkey  # noqa: E402
from routing import RouteRegistry, RoutingError, activate_input_set, activate_set  # noqa: E402
import routing  # noqa: E402


# ---- キー入力（Qt の表記）→ pynput の表記 ----
@pytest.mark.parametrize("qt,expected", [
    ("Ctrl+Alt+1", "<ctrl>+<alt>+1"),
    ("Shift+A", "<shift>+a"),
    ("Ctrl+F5", "<ctrl>+<f5>"),
    ("F5", "<f5>"),
    ("Meta+Shift+2", "<shift>+<cmd>+2"),
])
def test_qt_sequence_converts_to_pynput(qt, expected):
    result = qt_sequence_to_pynput(qt)
    assert valid_hotkey(result)
    assert result.split("+")[-1] == expected.split("+")[-1]


@pytest.mark.parametrize("qt", ["A", "1", "Ctrl+Foo+1", "", "F0", "F13", "Ctrl+"])
def test_qt_sequence_rejects_unusable(qt):
    assert qt_sequence_to_pynput(qt) == "" or not valid_hotkey(qt_sequence_to_pynput(qt))


def test_f_key_range_is_strict():
    assert valid_hotkey("<f12>") and valid_hotkey("<f1>")
    assert not valid_hotkey("<f0>") and not valid_hotkey("<f99>")


# ---- EQ の表示モードの判定 ----
def test_standard_10_and_31_band_layouts_are_detected():
    assert detect_mode(make_bands([0] * 10)) == "10"
    assert detect_mode(make_bands([0] * 31, freqs=BAND_FREQS_31, q=Q_31)) == "31"


def test_non_standard_bands_switch_to_parametric():
    assert detect_mode([{"freq": 1000.0, "q": 2.0, "gain": 3.0}] * 5) == "param"
    odd10 = make_bands([0] * 10)
    odd10[0]["freq"] = 40.0   # 標準の周波数ではない 10 バンドはパラメトリックで表示
    assert detect_mode(odd10) == "param"


# ---- 能力に応じた分岐（対応しない環境でも、案内して安全に止まる） ----
class NoDefaultBackend(MemoryBackend):
    supports_set_default = False


def _db(tmp_path, name):
    return Database(str(tmp_path / name))


def test_set_applies_without_switching_default_where_unsupported(tmp_path):
    db = _db(tmp_path, "nd.db")
    be = NoDefaultBackend(devices=[OutputDevice("hp", "H", "wired")])
    db.upsert_device("hp", "H", "wired", "output")
    sid = db.create_set("一台")
    db.save_set(sid, 1.0, None, [{"device_id": "hp", "volume": 0.5, "is_muted": False, "delay_ms": 0, "balance": 0}])
    result = activate_set(db, be, RouteRegistry(be), sid)
    assert result["default_switched"] is False
    assert be.devices["hp"].volume == pytest.approx(0.5)  # 音量は適用されている
    db.close()


def test_multi_device_set_refused_without_links(tmp_path):
    db = _db(tmp_path, "ml.db")

    class NoLinks(MemoryBackend):
        supports_links = False

    be = NoLinks(devices=[OutputDevice("a", "A", "wired"), OutputDevice("b", "B", "wired")])
    for d in be.list_outputs():
        db.upsert_device(d.device_id, d.name, "wired", "output")
    sid = db.create_set("二台")
    m = lambda d: {"device_id": d, "volume": 1.0, "is_muted": False, "delay_ms": 0, "balance": 0}  # noqa: E731
    db.save_set(sid, 1.0, None, [m("a"), m("b")])
    with pytest.raises(RoutingError, match="multi_unsupported"):
        activate_set(db, be, RouteRegistry(be), sid)
    db.close()


def test_input_activation_survives_transient_connection_refusal(tmp_path, monkeypatch):
    """再起動の直後、pactl が一時的に拒否しても、入力の適用は失敗せずに待つ。"""
    monkeypatch.setattr(routing.time, "sleep", lambda s: None)
    db = _db(tmp_path, "tr.db")

    class Flaky(MemoryBackend):
        def __init__(self):
            super().__init__(devices=[OutputDevice("hp", "H", "wired")],
                             inputs=[OutputDevice("mic", "M", "wired")])
            self.refusals = 0

        def restart_audio_server(self):
            super().restart_audio_server()
            self.refusals = 2  # 再起動の直後の数回だけ、接続が拒否される

        def list_inputs(self):
            if self.refusals > 0:
                self.refusals -= 1
                raise BackendError("Connection refused")
            return super().list_inputs()

    be = Flaky()
    for d in be.list_outputs():
        db.upsert_device(d.device_id, d.name, "wired", "output")
    sid = db.create_input_set("配信")
    db.save_input_set(sid, source_id="mic", dsp_enabled=True, monitor_target="hp")
    result = activate_input_set(db, be, RouteRegistry(be), sid)
    assert result["restarted"] is True
    assert db.active_input_set_ids() == [sid]
    db.close()


def test_base_backend_declares_no_optional_capabilities():
    class Plain(AudioBackend):
        name = "plain"
        def list_outputs(self): return []
        def set_volume(self, d, v): ...
        def set_mute(self, d, m): ...
    p = Plain()
    assert not (p.supports_set_default or p.supports_balance or p.supports_device_volume)
    with pytest.raises(Unsupported):
        p.set_default("x")


def test_memory_backend_has_all_capabilities():
    be = MemoryBackend()
    assert be.supports_set_default and be.supports_balance and be.supports_stream_move
