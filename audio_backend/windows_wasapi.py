"""Windows の Core Audio（WASAPI・pycaw 経由）。
対応: 出力と入力の一覧（方向で分ける）、既定の出力の音量・ミュート、アプリ別ミキサー（セッションの音量）。
未対応: 既定の出力の切替、複数台の同時出力、EQ、入力の処理、個別デバイスの音量。
pycaw は版を固定している（requirements.txt）。API の細部は実機で確認が必要。"""
from ctypes import POINTER, cast

from audio_backend.base import AppStream, AudioBackend, BackendError, OutputDevice, Unsupported, clamp01


def _pycaw():
    try:
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    except ImportError as e:
        raise BackendError("pycaw が必要です（pip install pycaw==20240210）") from e
    return AudioUtilities, IAudioEndpointVolume


def _name(d) -> str:
    # 名前が無いデバイス（一部の仮想デバイス）でも落ちないように、ID で代用する
    return str(getattr(d, "FriendlyName", None) or getattr(d, "id", "") or "?")


def _flow(d):
    """'output' / 'input' / None（判別できない場合）。"""
    flow = str(getattr(d, "flow", "") or getattr(d, "DataFlow", "") or "").lower()
    if "capture" in flow:
        return "input"
    if "render" in flow:
        return "output"
    return None


def _guess_connection(name: str) -> str:
    lowered = str(name or "").lower()
    if "bluetooth" in lowered or "hands-free" in lowered:
        return "bluetooth"
    return "unknown"


class WindowsBackend(AudioBackend):
    name = "wasapi"
    supports_streams = True

    def _speakers(self):
        AudioUtilities, _ = _pycaw()
        try:
            return AudioUtilities.GetSpeakers()
        except Exception as e:  # 既定の出力が無い（COMError: Element not found）
            raise BackendError("既定の出力デバイスが見つかりません。サウンドの設定でスピーカーを有効にしてください。") from e

    def _default_id(self) -> str:
        return self._speakers().GetId()

    def _endpoint(self):
        from comtypes import CLSCTX_ALL
        _, IAudioEndpointVolume = _pycaw()
        interface = self._speakers().Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))

    def _devices(self, direction: str):
        AudioUtilities, _ = _pycaw()
        try:
            devices = AudioUtilities.GetAllDevices()
        except Exception as e:
            raise BackendError(f"デバイスの一覧を取得できません: {e}") from e
        result = []
        for d in devices:
            # state の表記は pycaw の版で異なるため、文字列に "active" を含むかで判定する
            if "active" not in str(getattr(d, "state", "active")).lower():
                continue
            flow = _flow(d)
            if direction == "input" and flow != "input":
                continue
            if direction == "output" and flow == "input":  # 出力一覧にマイクを混ぜない
                continue
            result.append(d)
        return result

    def list_outputs(self):
        try:
            default_id = self._default_id()
            endpoint = self._endpoint()
            level = float(endpoint.GetMasterVolumeLevelScalar())
            muted = bool(endpoint.GetMute())
        except Exception:  # 既定の出力が無くても、接続中の一覧は出す
            default_id, level, muted = None, 1.0, False
        return [OutputDevice(
            device_id=d.id,
            name=_name(d),
            connection_type=_guess_connection(_name(d)),
            is_default=(d.id == default_id),
            volume=level if d.id == default_id else 1.0,
            muted=muted if d.id == default_id else False,
        ) for d in self._devices("output")]

    def list_inputs(self):
        AudioUtilities, _ = _pycaw()
        try:
            default_id = AudioUtilities.GetMicrophone().GetId()
        except Exception:
            default_id = None
        return [OutputDevice(device_id=d.id, name=_name(d), connection_type=_guess_connection(_name(d)),
                             is_default=(d.id == default_id)) for d in self._devices("input")]

    def set_volume(self, device_id, volume):
        if device_id != self._default_id():
            raise Unsupported("Windows では既定の出力だけ音量を変えられます。")
        self._endpoint().SetMasterVolumeLevelScalar(clamp01(volume), None)

    def set_mute(self, device_id, muted):
        if device_id != self._default_id():
            raise Unsupported("Windows では既定の出力だけミュートを切り替えられます。")
        self._endpoint().SetMute(1 if muted else 0, None)

    # ---- アプリ別ミキサー（セッション単位・プロセス ID で識別） ----
    def _sessions(self):
        AudioUtilities, _ = _pycaw()
        try:
            return AudioUtilities.GetAllSessions()
        except Exception as e:
            raise BackendError(f"アプリの音量一覧を取得できません: {e}") from e

    def list_streams(self):
        default_id = self._default_id()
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
            result.append(AppStream(str(pid), app, float(vol.GetMasterVolume()), bool(vol.GetMute()), default_id))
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
