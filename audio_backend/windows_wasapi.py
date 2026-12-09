"""Windows の Core Audio（WASAPI・pycaw 経由）。
現時点で対応しているのは「既定の出力の音量・ミュート」と「デバイス一覧」。
既定デバイスの切り替え・複数台同時出力・EQ は未対応（README の制限事項を参照）。
pycaw の細かい挙動は実機での確認が必要。"""
from ctypes import POINTER, cast

from audio_backend.base import AudioBackend, BackendError, OutputDevice, Unsupported, clamp01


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

    def _default_endpoint(self):
        from comtypes import CLSCTX_ALL
        AudioUtilities, IAudioEndpointVolume = _pycaw()
        speakers = AudioUtilities.GetSpeakers()
        interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))

    def _default_id(self) -> str:
        AudioUtilities, _ = _pycaw()
        return AudioUtilities.GetSpeakers().GetId()

    def list_outputs(self):
        AudioUtilities, _ = _pycaw()
        default_id = self._default_id()
        endpoint = self._default_endpoint()
        level = float(endpoint.GetMasterVolumeLevelScalar())
        muted = bool(endpoint.GetMute())
        result = []
        for d in AudioUtilities.GetAllDevices():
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
        self._default_endpoint().SetMasterVolumeLevelScalar(clamp01(volume), None)

    def set_mute(self, device_id, muted):
        if device_id != self._default_id():
            raise Unsupported("Windows では既定の出力だけミュートを切り替えられます。")
        self._default_endpoint().SetMute(1 if muted else 0, None)
