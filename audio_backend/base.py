"""オーディオ制御の共通インターフェース。OS ごとの実装はこれを継承する。"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace


class BackendError(RuntimeError):
    """OS の音声機能の呼び出しに失敗したとき。メッセージはそのまま表示される。"""


class Unsupported(BackendError):
    """このOS・このバックエンドでは未対応の操作。"""


def clamp01(value) -> float:
    return max(0.0, min(1.0, float(value)))


@dataclass(frozen=True)
class OutputDevice:
    device_id: str
    name: str
    connection_type: str = "unknown"  # wired / bluetooth / virtual / unknown
    is_default: bool = False
    volume: float = 1.0  # 0.0 - 1.0
    muted: bool = False


class AudioBackend(ABC):
    name = "base"
    supports_combine = False  # 複数台への同時出力（結合シンク）に対応するか
    supports_eq = False

    @abstractmethod
    def list_outputs(self) -> list:
        """出力デバイスの一覧（OutputDevice）を返す。"""

    @abstractmethod
    def set_volume(self, device_id: str, volume: float) -> None:
        """volume は 0.0〜1.0。"""

    @abstractmethod
    def set_mute(self, device_id: str, muted: bool) -> None:
        """ミュートの切り替え。"""

    def set_default(self, device_id: str) -> None:
        raise Unsupported("既定の出力の切り替えは、このOSでは未対応です。")

    def create_combined_sink(self, name: str, device_ids: list) -> str:
        raise Unsupported("複数台への同時出力は、このOSでは未対応です。")

    def remove_combined_sink(self, name: str) -> None:
        return None

    def apply_eq(self, bands: list, preamp_db: float) -> str:
        raise Unsupported("EQ は、このOSでは未対応です。")


class MemoryBackend(AudioBackend):
    """実機がない環境とテスト用。状態はメモリ上にだけ持つ。"""
    name = "memory"
    supports_combine = True
    supports_eq = True

    def __init__(self, devices=None):
        self.devices = {d.device_id: d for d in (devices or [])}
        self.default = None
        self.combined = {}
        self.eq = None

    def list_outputs(self):
        return [replace(d, is_default=(d.device_id == self.default)) for d in self.devices.values()]

    def _get(self, device_id):
        if device_id not in self.devices:
            raise BackendError(f"device not found: {device_id}")
        return self.devices[device_id]

    def set_volume(self, device_id, volume):
        self.devices[device_id] = replace(self._get(device_id), volume=clamp01(volume))

    def set_mute(self, device_id, muted):
        self.devices[device_id] = replace(self._get(device_id), muted=bool(muted))

    def set_default(self, device_id):
        if device_id not in self.devices and device_id not in self.combined:
            raise BackendError(f"device not found: {device_id}")
        self.default = device_id

    def create_combined_sink(self, name, device_ids):
        for did in device_ids:
            self._get(did)
        self.combined[name] = list(device_ids)
        return name

    def remove_combined_sink(self, name):
        self.combined.pop(name, None)

    def apply_eq(self, bands, preamp_db):
        self.eq = (list(bands), float(preamp_db))
        return "memory"
