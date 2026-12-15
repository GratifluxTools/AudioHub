"""オーディオ制御の共通インターフェース。OS ごとの実装はこれを継承する。
対応していない操作は Unsupported を投げ、GUI 側で理由を表示する。"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace

from dsp_engine import INPUT_PREFIX, OUT_EQ_NAME, OUT_EQ_SINK

NOT_SUPPORTED = "この操作は、このOS・このバックエンドでは未対応です。"


class BackendError(RuntimeError):
    """OS の音声機能の呼び出しに失敗したとき。メッセージはそのまま表示される。"""


class Unsupported(BackendError):
    """このOS・このバックエンドでは未対応の操作。"""


def clamp01(value) -> float:
    return max(0.0, min(1.0, float(value)))


def clamp(value, lo, hi) -> float:
    return max(lo, min(hi, float(value)))


@dataclass(frozen=True)
class OutputDevice:
    """出力・入力デバイス。volume は 0.0〜1.0、balance は -1.0（左）〜 1.0（右）。"""
    device_id: str
    name: str
    connection_type: str = "unknown"
    is_default: bool = False
    volume: float = 1.0
    muted: bool = False
    balance: float = 0.0


@dataclass(frozen=True)
class AppStream:
    stream_id: str
    app_name: str
    volume: float
    muted: bool
    sink_id: str


class AudioBackend(ABC):
    name = "base"
    supports_links = False         # 同時出力・入力モニター（ループバック）
    supports_streams = False       # アプリ別ミキサー（一覧・音量・ミュート）
    supports_eq = False
    supports_input_dsp = False     # 入力の処理チェーン
    # 以下は画面の表示を決める「できること」。False の操作は画面で無効にし、理由を示す
    supports_device_volume = False # 任意の出力機器の音量・ミュート
    supports_balance = False       # 左右バランス
    supports_input_volume = False  # 入力機器（マイク）の音量・ミュート
    supports_set_default = False   # 既定の出力の切替
    supports_stream_move = False   # アプリの出力先の切替

    # ---- 出力 ----
    @abstractmethod
    def list_outputs(self) -> list: ...

    def device_ids(self) -> tuple:
        """機器の増減を軽く調べるための ID の並び（既定の実装は一覧を取って作る）。"""
        ids = [d.device_id for d in self.list_outputs()]
        try:
            ids += [d.device_id for d in self.list_inputs()]
        except BackendError:
            pass
        return tuple(sorted(ids))

    @abstractmethod
    def set_volume(self, device_id: str, volume: float) -> None: ...

    @abstractmethod
    def set_mute(self, device_id: str, muted: bool) -> None: ...

    def set_channel_volumes(self, device_id: str, left: float, right: float) -> None:
        raise Unsupported(NOT_SUPPORTED)

    def set_default(self, device_id: str) -> None:
        raise Unsupported(NOT_SUPPORTED)

    def toggle_default_output_mute(self) -> None:
        raise Unsupported(NOT_SUPPORTED)

    # ---- 入力 ----
    def list_inputs(self) -> list:
        raise Unsupported(NOT_SUPPORTED)

    def set_input_volume(self, device_id: str, volume: float) -> None:
        raise Unsupported(NOT_SUPPORTED)

    def set_input_mute(self, device_id: str, muted: bool) -> None:
        raise Unsupported(NOT_SUPPORTED)

    def toggle_default_input_mute(self) -> None:
        raise Unsupported(NOT_SUPPORTED)

    # ---- 接続（同時出力・モニター） ----
    def create_null_sink(self, name: str) -> None:
        raise Unsupported(NOT_SUPPORTED)

    def remove_null_sink(self, name: str) -> None:
        return None

    def link(self, source_id: str, sink_id: str, latency_ms: int) -> str:
        raise Unsupported(NOT_SUPPORTED)

    def unlink(self, handle: str) -> None:
        return None

    # ---- アプリ別ミキサー ----
    def list_streams(self) -> list:
        raise Unsupported(NOT_SUPPORTED)

    def set_stream_volume(self, stream_id: str, volume: float) -> None:
        raise Unsupported(NOT_SUPPORTED)

    def set_stream_mute(self, stream_id: str, muted: bool) -> None:
        raise Unsupported(NOT_SUPPORTED)

    def move_stream(self, stream_id: str, sink_id: str) -> None:
        raise Unsupported(NOT_SUPPORTED)

    # ---- 設定ファイル（PipeWire の EQ・入力処理） ----
    def rnnoise_plugin(self):
        return None

    def conf_pending(self, name: str, text) -> bool:
        """設定 name を text にすると変わるか（text が None なら「削除」）。"""
        return False

    def write_conf(self, name: str, text) -> None:
        """text が None なら設定を削除する。反映には再起動が必要。"""
        if text is not None:
            raise Unsupported(NOT_SUPPORTED)

    def list_confs(self) -> list:
        return []

    def restart_audio_server(self) -> None:
        raise Unsupported(NOT_SUPPORTED)

    def cleanup_session(self) -> None:
        """起動時に、前回の AudioHub が作った接続を外す。"""
        return None


class MemoryBackend(AudioBackend):
    """実機がない環境とテスト用。状態はメモリ上にだけ持つ（設定の反映も模擬する）。"""
    name = "memory"
    supports_links = True
    supports_streams = True
    supports_eq = True
    supports_input_dsp = True
    supports_device_volume = True
    supports_balance = True
    supports_input_volume = True
    supports_set_default = True
    supports_stream_move = True

    def __init__(self, devices=None, inputs=None, streams=None, rnnoise=None):
        self.devices = {d.device_id: d for d in (devices or [])}
        self.inputs = {d.device_id: d for d in (inputs or [])}
        self.streams = {s.stream_id: s for s in (streams or [])}
        self.default = None
        self.null_sinks = set()
        self.links = {}
        self.confs = {}
        self.rnnoise = rnnoise
        self.restarts = 0
        self._seq = 0

    def _dev(self, device_id):
        if device_id in self.devices:
            return self.devices[device_id]
        raise BackendError(f"device not found: {device_id}")

    def _input(self, device_id):
        if device_id in self.inputs:
            return self.inputs[device_id]
        raise BackendError(f"input not found: {device_id}")

    def list_outputs(self):
        return [replace(d, is_default=(d.device_id == self.default)) for d in self.devices.values()]

    def set_volume(self, device_id, volume):
        self.devices[device_id] = replace(self._dev(device_id), volume=clamp01(volume), balance=0.0)

    def set_mute(self, device_id, muted):
        self.devices[device_id] = replace(self._dev(device_id), muted=bool(muted))

    def set_channel_volumes(self, device_id, left, right):
        vol = max(clamp01(left), clamp01(right))
        bal = (clamp01(right) - clamp01(left)) / vol if vol > 0 else 0.0
        self.devices[device_id] = replace(self._dev(device_id), volume=vol, balance=clamp(bal, -1, 1))

    def set_default(self, device_id):
        if device_id not in self.devices and device_id not in self.null_sinks:
            raise BackendError(f"device not found: {device_id}")
        self.default = device_id

    def toggle_default_output_mute(self):
        if self.default in self.devices:
            self.set_mute(self.default, not self.devices[self.default].muted)

    def list_inputs(self):
        return list(self.inputs.values())

    def set_input_volume(self, device_id, volume):
        self.inputs[device_id] = replace(self._input(device_id), volume=clamp01(volume))

    def set_input_mute(self, device_id, muted):
        self.inputs[device_id] = replace(self._input(device_id), muted=bool(muted))

    def create_null_sink(self, name):
        self.null_sinks.add(name)

    def remove_null_sink(self, name):
        self.null_sinks.discard(name)

    def link(self, source_id, sink_id, latency_ms):
        if sink_id not in self.devices:
            raise BackendError(f"device not found: {sink_id}")
        self._seq += 1
        handle = f"link{self._seq}"
        self.links[handle] = (source_id, sink_id, latency_ms)
        return handle

    def unlink(self, handle):
        self.links.pop(handle, None)

    def list_streams(self):
        return list(self.streams.values())

    def set_stream_volume(self, stream_id, volume):
        self.streams[stream_id] = replace(self.streams[stream_id], volume=clamp01(volume))

    def set_stream_mute(self, stream_id, muted):
        self.streams[stream_id] = replace(self.streams[stream_id], muted=bool(muted))

    def move_stream(self, stream_id, sink_id):
        self.streams[stream_id] = replace(self.streams[stream_id], sink_id=sink_id)

    def rnnoise_plugin(self):
        return self.rnnoise

    def conf_pending(self, name, text):
        return self.confs.get(name) != text

    def write_conf(self, name, text):
        if text is None:
            self.confs.pop(name, None)
        else:
            self.confs[name] = text
        if name == OUT_EQ_NAME:
            if text is None:
                self.devices.pop(OUT_EQ_SINK, None)
            else:
                self.devices[OUT_EQ_SINK] = OutputDevice(OUT_EQ_SINK, "AudioHub EQ", "virtual")
        if name.startswith(INPUT_PREFIX):
            out = f"{name}_output"
            if text is None:
                self.inputs.pop(out, None)
            else:
                self.inputs[out] = OutputDevice(out, out, "virtual")

    def list_confs(self):
        return list(self.confs)

    def restart_audio_server(self):
        # 実際の再起動と同じく、接続はすべて消える（設定ファイルは残る）
        self.restarts += 1
        self.links.clear()
        self.null_sinks.clear()

    def cleanup_session(self):
        self.links.clear()
        self.null_sinks.clear()
