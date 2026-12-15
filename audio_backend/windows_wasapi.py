"""Windows の Core Audio（WASAPI）。
- 出力と入力は IMMDeviceEnumerator で方向（Render / Capture）ごとに取得する。
- 機器ごとの音量・ミュート・左右バランスは、IMMDeviceEnumerator.GetDevice で機器を開き、
  IAudioEndpointVolume を使う（既定以外の機器にも効く）。
- pycaw は「名前」と「アプリ別セッション」に使う（GetAllDevices は方向の情報を返さないため、方向は COM で判定）。
対応: 出力・入力の一覧、全出力の音量・ミュート・バランス、全入力の音量・ミュート、既定の出力のミュート切替、
      アプリ別ミキサー（音量・ミュート）。
未対応: 既定の出力の切替（非公開 API のため）、複数台の同時出力、EQ、入力の処理、アプリの出力先の切替。
COM の初期化はワーカースレッドごとに tasks.Task が行う。実機での動作は要確認。"""
from ctypes import POINTER, cast

from audio_backend.base import AppStream, AudioBackend, BackendError, OutputDevice, Unsupported, clamp01

E_RENDER = 0            # 出力
E_CAPTURE = 1           # 入力
E_CONSOLE = 0           # 通常の用途（既定の役割）
DEVICE_STATE_ACTIVE = 0x1
MMDEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"

WIRED_HINTS = ("usb", "hdmi", "displayport", "realtek", "speaker", "headphone", "headset", "line",
               "dac", "microphone", "スピーカー", "ヘッドホン", "マイク")
BLUETOOTH_HINTS = ("bluetooth", "hands-free", "airpods", "buds")
VIRTUAL_HINTS = ("virtual", "vb-audio", "cable", "voicemeeter")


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


def _endpoint_volume(device_id: str):
    """機器（出力でも入力でも）の IAudioEndpointVolume。"""
    from comtypes import CLSCTX_ALL
    _, IAudioEndpointVolume, _ = _pycaw()
    try:
        device = _enumerator().GetDevice(device_id)
    except Exception as e:
        raise BackendError(f"機器が見つかりません: {device_id}") from e
    interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(IAudioEndpointVolume))


def read_levels(endpoint):
    """(音量, バランス, ミュート) を読む。バランスは左右の差（左が小さいほど負）。"""
    count = endpoint.GetChannelCount()
    if count >= 2:
        left = float(endpoint.GetChannelVolumeLevelScalar(0))
        right = float(endpoint.GetChannelVolumeLevelScalar(1))
        volume = max(left, right)
        balance = (right - left) / volume if volume > 0 else 0.0
    else:
        volume = float(endpoint.GetMasterVolumeLevelScalar())
        balance = 0.0
    return clamp01(volume), round(balance, 3), bool(endpoint.GetMute())


def connection_kind(name: str) -> str:
    """名前から接続の種類を推定する（判定できなければ unknown）。"""
    lowered = str(name or "").lower()
    if any(h in lowered for h in BLUETOOTH_HINTS):
        return "bluetooth"
    if any(h in lowered for h in VIRTUAL_HINTS):
        return "virtual"
    if any(h in lowered for h in WIRED_HINTS):
        return "wired"
    return "unknown"


class WindowsBackend(AudioBackend):
    name = "wasapi"
    supports_streams = True
    supports_device_volume = True
    supports_balance = True
    supports_input_volume = True

    def _default_render(self) -> str:
        device = default_id(E_RENDER)
        if device is None:
            raise BackendError("既定の出力デバイスが見つかりません。サウンドの設定でスピーカーを有効にしてください。")
        return device

    def _with_levels(self, device_id, default_flag):
        try:
            volume, balance, muted = read_levels(_endpoint_volume(device_id))
        except Exception:  # 一つの機器が読めなくても、一覧全体は出す
            volume, balance, muted = 1.0, 0.0, False
        return volume, balance, muted

    def list_outputs(self):
        try:
            ids = endpoint_ids(E_RENDER)
        except Exception as e:
            raise BackendError(f"出力デバイスの一覧を取得できません: {e}") from e
        default = default_id(E_RENDER)
        names = friendly_names()
        result = []
        for device_id in ids:
            name = names.get(device_id, device_id)
            volume, balance, muted = self._with_levels(device_id, device_id == default)
            result.append(OutputDevice(device_id=device_id, name=name, connection_type=connection_kind(name),
                                       is_default=(device_id == default), volume=volume,
                                       muted=muted, balance=balance))
        return result

    def list_inputs(self):
        try:
            ids = endpoint_ids(E_CAPTURE)
        except Exception as e:
            raise BackendError(f"入力デバイスの一覧を取得できません: {e}") from e
        default = default_id(E_CAPTURE)
        names = friendly_names()
        result = []
        for device_id in ids:
            name = names.get(device_id, device_id)
            volume, _balance, muted = self._with_levels(device_id, False)
            result.append(OutputDevice(device_id=device_id, name=name, connection_type=connection_kind(name),
                                       is_default=(device_id == default), volume=volume, muted=muted))
        return result

    def device_ids(self) -> tuple:
        # 変化の検知だけなら、ID の比較で足りる（名前や音量を毎回読まない）
        return tuple(sorted(endpoint_ids(E_RENDER) + endpoint_ids(E_CAPTURE)))

    # ---- 機器ごとの音量・ミュート・バランス ----
    def set_volume(self, device_id, volume):
        _endpoint_volume(device_id).SetMasterVolumeLevelScalar(clamp01(volume), None)

    def set_mute(self, device_id, muted):
        _endpoint_volume(device_id).SetMute(1 if muted else 0, None)

    def set_channel_volumes(self, device_id, left, right):
        endpoint = _endpoint_volume(device_id)
        count = endpoint.GetChannelCount()
        for ch in range(count):
            level = left if ch == 0 else right if ch == 1 else max(left, right)
            endpoint.SetChannelVolumeLevelScalar(ch, clamp01(level), None)

    def toggle_default_output_mute(self):
        endpoint = _endpoint_volume(self._default_render())
        endpoint.SetMute(0 if endpoint.GetMute() else 1, None)

    def set_input_volume(self, device_id, volume):
        _endpoint_volume(device_id).SetMasterVolumeLevelScalar(clamp01(volume), None)

    def set_input_mute(self, device_id, muted):
        _endpoint_volume(device_id).SetMute(1 if muted else 0, None)

    def toggle_default_input_mute(self):
        device = default_id(E_CAPTURE)
        if device is None:
            raise BackendError("既定のマイクが見つかりません。")
        endpoint = _endpoint_volume(device)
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
