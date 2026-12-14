"""Windows の Core Audio（WASAPI）。出力と入力は IMMDeviceEnumerator で方向（Render / Capture）ごとに取得する。
pycaw は「名前の取得」「セッション（アプリ別）」に使い、方向の判定は COM を直接使う
（pycaw の GetAllDevices は方向の情報を返さないため）。
対応: 出力・入力の一覧、既定の出力の音量・ミュート（切替を含む）、アプリ別ミキサー（音量・ミュート）。
未対応: 既定の出力の切替、個別デバイスの音量、複数台の同時出力、EQ、入力の処理。
COM の初期化はワーカースレッドごとに tasks.Task が行う。実機での動作は要確認。"""
from ctypes import POINTER, cast

from audio_backend.base import AppStream, AudioBackend, BackendError, OutputDevice, Unsupported, clamp01

E_RENDER = 0            # 出力
E_CAPTURE = 1           # 入力
E_CONSOLE = 0           # 通常の用途（既定の役割）
DEVICE_STATE_ACTIVE = 0x1
MMDEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"


def _pycaw():
    try:
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume, IMMDeviceEnumerator
    except ImportError as e:
        raise BackendError("pycaw が必要です（pip install pycaw==20240210）") from e
    return AudioUtilities, IAudioEndpointVolume, IMMDeviceEnumerator


def _enumerator():
    from comtypes import CLSCTX_ALL, CoCreateInstance, GUID
    _, _, IMMDeviceEnumerator = _pycaw()
    return CoCreateInstance(GUID(MMDEVICE_ENUMERATOR), interface=IMMDeviceEnumerator, clsctx=CLSCTX_ALL)


def endpoint_ids(flow: int) -> list:
    """有効な端末の ID 一覧（flow: E_RENDER か E_CAPTURE）。"""
    enumerator = _enumerator()
    collection = enumerator.EnumAudioEndpoints(flow, DEVICE_STATE_ACTIVE)
    return [collection.Item(i).GetId() for i in range(collection.GetCount())]


def default_id(flow: int):
    """既定の端末の ID。既定が無い（機器が無い・無効）時は None。"""
    try:
        return _enumerator().GetDefaultAudioEndpoint(flow, E_CONSOLE).GetId()
    except Exception:
        return None


def friendly_names() -> dict:
    """ID → 表示名。取得できなければ空（呼び出し側は ID で代用する）。"""
    try:
        AudioUtilities, _, _ = _pycaw()
        return {d.id: (d.FriendlyName or d.id) for d in AudioUtilities.GetAllDevices()}
    except Exception:
        return {}


def _guess_connection(name: str) -> str:
    lowered = str(name or "").lower()
    if "bluetooth" in lowered or "hands-free" in lowered:
        return "bluetooth"
    return "unknown"


class WindowsBackend(AudioBackend):
    name = "wasapi"
    supports_streams = True

    def _default_endpoint(self):
        from comtypes import CLSCTX_ALL
        _, IAudioEndpointVolume, _ = _pycaw()
        try:
            device = _enumerator().GetDefaultAudioEndpoint(E_RENDER, E_CONSOLE)
        except Exception as e:
            raise BackendError("既定の出力デバイスが見つかりません。サウンドの設定でスピーカーを有効にしてください。") from e
        interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))

    def list_outputs(self):
        try:
            ids = endpoint_ids(E_RENDER)
        except Exception as e:
            raise BackendError(f"出力デバイスの一覧を取得できません: {e}") from e
        default = default_id(E_RENDER)
        level, muted = 1.0, False
        if default is not None:
            try:
                endpoint = self._default_endpoint()
                level = float(endpoint.GetMasterVolumeLevelScalar())
                muted = bool(endpoint.GetMute())
            except Exception:
                pass
        names = friendly_names()
        result = []
        for device_id in ids:
            name = names.get(device_id, device_id)
            is_default = device_id == default
            result.append(OutputDevice(
                device_id=device_id, name=name, connection_type=_guess_connection(name),
                is_default=is_default,
                volume=level if is_default else 1.0,
                muted=muted if is_default else False))
        return result

    def list_inputs(self):
        try:
            ids = endpoint_ids(E_CAPTURE)
        except Exception as e:
            raise BackendError(f"入力デバイスの一覧を取得できません: {e}") from e
        default = default_id(E_CAPTURE)
        names = friendly_names()
        return [OutputDevice(device_id=i, name=names.get(i, i), connection_type=_guess_connection(names.get(i, i)),
                             is_default=(i == default)) for i in ids]

    def set_volume(self, device_id, volume):
        if device_id != default_id(E_RENDER):
            raise Unsupported("Windows では既定の出力だけ音量を変えられます。")
        self._default_endpoint().SetMasterVolumeLevelScalar(clamp01(volume), None)

    def set_mute(self, device_id, muted):
        if device_id != default_id(E_RENDER):
            raise Unsupported("Windows では既定の出力だけミュートを切り替えられます。")
        self._default_endpoint().SetMute(1 if muted else 0, None)

    def toggle_default_output_mute(self):
        endpoint = self._default_endpoint()
        endpoint.SetMute(0 if endpoint.GetMute() else 1, None)

    # ---- アプリ別ミキサー（セッション単位・プロセス ID で識別） ----
    def _sessions(self):
        AudioUtilities, _, _ = _pycaw()
        try:
            return AudioUtilities.GetAllSessions()
        except Exception as e:
            raise BackendError(f"アプリの音量一覧を取得できません: {e}") from e

    def list_streams(self):
        sink = default_id(E_RENDER) or ""
        result = []
        for s in self._sessions():
            pid = getattr(s, "ProcessId", None)
            if not pid:  # システムの音など、プロセスの無いものは除く
                continue
            try:
                proc = getattr(s, "Process", None)
                app = proc.name() if proc else "?"
            except Exception:
                app = "?"
            vol = s.SimpleAudioVolume
            result.append(AppStream(str(pid), app, float(vol.GetMasterVolume()), bool(vol.GetMute()), sink))
        return result

    def _session_volume(self, stream_id):
        for s in self._sessions():
            if str(getattr(s, "ProcessId", "")) == str(stream_id):
                return s.SimpleAudioVolume
        raise BackendError("そのアプリは既に終了しています。")

    def set_stream_volume(self, stream_id, volume):
        self._session_volume(stream_id).SetMasterVolume(clamp01(volume), None)

    def set_stream_mute(self, stream_id, muted):
        self._session_volume(stream_id).SetMute(1 if muted else 0, None)

    def move_stream(self, stream_id, sink_id):
        raise Unsupported("Windows では、アプリの出力先の切り替えはこのアプリからはできません。")
