"""Windows の Core Audio（WASAPI・pycaw 経由）。
現時点で対応しているのは「デバイス一覧」と「既定の出力の音量・ミュート」。
既定デバイスの切り替え・複数台同時出力・EQ は未対応（README の制限事項を参照）。
pycaw の細かい挙動は実機での確認が必要。"""
from ctypes import POINTER, cast

from audio_backend.base import AudioBackend, BackendError, OutputDevice, Unsupported, clamp01

NO_DEFAULT_HINT = "既定の出力デバイスが見つかりません。サウンドの設定でスピーカーを有効にしてください。"


def _pycaw():
    try:
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    except ImportError as e:
        raise BackendError("pycaw が必要です（pip install pycaw）") from e
    return AudioUtilities, IAudioEndpointVolume


def _guess_connection(name: str) -> str:
    lowered = name.lower()
    if "bluetooth" in lowered or "hands-free" in lowered:
        return "bluetooth"
    return "unknown"


class WindowsBackend(AudioBackend):
    name = "wasapi"

    def _speakers(self):
        """既定の出力デバイス。無い場合（COMError: Element not found）は BackendError にする。"""
        AudioUtilities, _ = _pycaw()
        try:
            return AudioUtilities.GetSpeakers()
        except Exception as e:
            raise BackendError(NO_DEFAULT_HINT) from e

    def _default_id(self) -> str:
        return self._speakers().GetId()

    def _endpoint(self):
        from comtypes import CLSCTX_ALL
        _, IAudioEndpointVolume = _pycaw()
        interface = self._speakers().Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))

    def list_outputs(self):
        AudioUtilities, _ = _pycaw()
        # 既定の出力が無くても、接続中のデバイス一覧は表示できるようにする
        try:
            default_id = self._default_id()
            endpoint = self._endpoint()
            level = float(endpoint.GetMasterVolumeLevelScalar())
            muted = bool(endpoint.GetMute())
        except Exception:
            default_id, level, muted = None, 1.0, False
        try:
            devices = AudioUtilities.GetAllDevices()
        except Exception as e:
            raise BackendError(f"出力デバイスの一覧を取得できません: {e}") from e

        result = []
        for d in devices:
            # state の表記は pycaw のバージョンで異なるため、文字列に "active" を含むかで判定する
            if "active" not in str(getattr(d, "state", "active")).lower():
                continue
            is_default = d.id == default_id
            result.append(OutputDevice(
                device_id=d.id,
                name=d.FriendlyName,
                connection_type=_guess_connection(d.FriendlyName),
                is_default=is_default,
                volume=level if is_default else 1.0,
                muted=muted if is_default else False,
            ))
        return result

    def set_volume(self, device_id, volume):
        if device_id != self._default_id():
            raise Unsupported("Windows では既定の出力だけ音量を変えられます。")
        self._endpoint().SetMasterVolumeLevelScalar(clamp01(volume), None)

    def set_mute(self, device_id, muted):
        if device_id != self._default_id():
            raise Unsupported("Windows では既定の出力だけミュートを切り替えられます。")
        self._endpoint().SetMute(1 if muted else 0, None)
