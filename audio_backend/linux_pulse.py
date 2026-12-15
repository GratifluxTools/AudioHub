"""Linux の PulseAudio 互換 API（pactl）を使う実装。PipeWire の pipewire-pulse 上でも動く。
pactl の出力は LC_ALL=C で受ける（日本語ロケールでも解析できるように）。"""
import json
import os
import re
import shutil
import subprocess

from audio_backend.base import AppStream, AudioBackend, BackendError, OutputDevice, clamp01

HIDDEN_SINKS = ("audiohub_set",)     # 内部用の仮想出力（一覧には出さない）
OUR_MARK = "AudioHub"                # 自分が作った接続の印（sink-input の application.name）
OUR_PREFIX = "audiohub_"             # 自分が作った仮想デバイス名の接頭辞
OUR_MODULES = ("module-loopback", "module-null-sink")
MIN_PACTL_JSON = 16                  # pactl -f json に対応する最小のメジャー版数
_checked_version = []


def _env():
    return {**os.environ, "LC_ALL": "C"}


def run_pactl(*args: str) -> str:
    if not shutil.which("pactl"):
        raise BackendError("pactl が見つかりません。Linux のセットアップ（画面下の案内）から導入してください。")
    try:
        result = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=10,
                                check=True, env=_env())
    except subprocess.CalledProcessError as e:
        raise BackendError(e.stderr.strip() or str(e)) from e
    except subprocess.TimeoutExpired as e:
        raise BackendError("pactl の応答がありません") from e
    return result.stdout


def pactl_major_version(text: str):
    m = re.search(r"(\d+)\.", text or "")
    return int(m.group(1)) if m else None


def check_pactl_version() -> None:
    """pactl -f json が使えるか確認する（古い PulseAudio では案内を出す）。一度だけ確認する。"""
    if _checked_version:
        return
    major = pactl_major_version(run_pactl("--version"))
    if major is not None and major < MIN_PACTL_JSON:
        raise BackendError(f"pactl {major} は古く、AudioHub に対応していません（版 {MIN_PACTL_JSON} 以上が必要です）。")
    _checked_version.append(True)


def connection_from_props(props: dict) -> str:
    bus = str(props.get("device.bus", "")).lower()
    api = str(props.get("device.api", "")).lower()
    if bus == "bluetooth" or "bluez" in api:
        return "bluetooth"
    return "wired" if bus else "unknown"


def _channel_percent(value):
    try:
        return float(str(value).strip().rstrip("%"))
    except ValueError:
        return None


def _channels(volume: dict) -> list:
    return [v for v in (_channel_percent(ch.get("value_percent")) for ch in (volume or {}).values())
            if v is not None]


def _volume_and_balance(volume: dict):
    """音量は左右の大きい方、バランスは左右の差（左が小さいほど負）。"""
    chans = _channels(volume)
    if not chans:
        return 1.0, 0.0
    level = max(chans) / 100
    balance = 0.0
    if len(chans) >= 2 and max(chans[:2]) > 0:
        balance = round((chans[1] - chans[0]) / max(chans[:2]), 3)
    return clamp01(level), balance


def parse_pactl_sinks(sinks_json: str, default_name: str) -> list:
    result = []
    for s in json.loads(sinks_json or "[]"):
        name = s.get("name", "")
        if not name or name in HIDDEN_SINKS:
            continue
        volume, balance = _volume_and_balance(s.get("volume", {}))
        result.append(OutputDevice(
            device_id=name,
            name=s.get("description") or name,
            connection_type=connection_from_props(s.get("properties", {})),
            is_default=(name == default_name),
            volume=volume,
            muted=bool(s.get("mute", False)),
            balance=balance,
        ))
    return result


def parse_pactl_sources(sources_json: str, default_name: str) -> list:
    result = []
    for s in json.loads(sources_json or "[]"):
        name = s.get("name", "")
        if not name or s.get("monitor_of_sink"):
            continue
        volume, _ = _volume_and_balance(s.get("volume", {}))
        result.append(OutputDevice(
            device_id=name,
            name=s.get("description") or name,
            connection_type=connection_from_props(s.get("properties", {})),
            is_default=(name == default_name),
            volume=volume,
            muted=bool(s.get("mute", False)),
        ))
    return result


def sink_index_map(sinks: list) -> dict:
    return {s.get("index"): s.get("name", "") for s in sinks}


def parse_pactl_sink_inputs(sink_inputs_json: str, sink_names: dict) -> list:
    """アプリ別ストリーム。内部用（module-* や AudioHub 自身の接続）は隠す。"""
    result = []
    for si in json.loads(sink_inputs_json or "[]"):
        props = si.get("properties", {})
        app = str(props.get("application.name") or props.get("media.name") or "?")
        if app == OUR_MARK or app.startswith("module-"):
            continue
        volume, _ = _volume_and_balance(si.get("volume", {}))
        result.append(AppStream(
            stream_id=str(si.get("index")),
            app_name=app,
            volume=volume,
            muted=bool(si.get("mute", False)),
            sink_id=sink_names.get(si.get("sink"), ""),
        ))
    return result


def _modules() -> list:
    return json.loads(run_pactl("-f", "json", "list", "modules") or "[]")


def _pct(v: float) -> str:
    return f"{round(clamp01(v) * 100)}%"


class LinuxPulseBackend(AudioBackend):
    name = "pulse"
    supports_links = True
    supports_streams = True
    supports_device_volume = True
    supports_balance = True
    supports_input_volume = True
    supports_set_default = True
    supports_stream_move = True

    def __init__(self):
        self._channels = {}  # 機器名 -> チャンネル数（一覧の取得時に覚える）

    def list_outputs(self):
        check_pactl_version()
        default_name = run_pactl("get-default-sink").strip()
        sinks_json = run_pactl("-f", "json", "list", "sinks")
        for s in json.loads(sinks_json or "[]"):
            if s.get("name"):
                self._channels[s["name"]] = max(1, len(s.get("volume", {})))
        return parse_pactl_sinks(sinks_json, default_name)

    def _channel_count(self, device_id: str) -> int:
        if device_id in self._channels:
            return self._channels[device_id]
        for s in json.loads(run_pactl("-f", "json", "list", "sinks") or "[]"):
            if s.get("name") == device_id:
                self._channels[device_id] = max(1, len(s.get("volume", {})))
                return self._channels[device_id]
        return 2

    def set_volume(self, device_id, volume):
        run_pactl("set-sink-volume", device_id, _pct(volume))

    def set_channel_volumes(self, device_id, left, right):
        """チャンネル数に合わせて渡す（モノラル・サラウンドでも失敗しないように）。"""
        count = self._channel_count(device_id)
        if count == 1:
            run_pactl("set-sink-volume", device_id, _pct(max(left, right)))
            return
        values = [_pct(left), _pct(right)] + [_pct(max(left, right))] * (count - 2)
        run_pactl("set-sink-volume", device_id, *values[:count])

    def set_mute(self, device_id, muted):
        run_pactl("set-sink-mute", device_id, "1" if muted else "0")

    def set_default(self, device_id):
        run_pactl("set-default-sink", device_id)

    def toggle_default_output_mute(self):
        run_pactl("set-sink-mute", "@DEFAULT_SINK@", "toggle")

    def list_inputs(self):
        check_pactl_version()
        default_name = run_pactl("get-default-source").strip()
        return parse_pactl_sources(run_pactl("-f", "json", "list", "sources"), default_name)

    def set_input_volume(self, device_id, volume):
        run_pactl("set-source-volume", device_id, _pct(volume))

    def set_input_mute(self, device_id, muted):
        run_pactl("set-source-mute", device_id, "1" if muted else "0")

    def toggle_default_input_mute(self):
        run_pactl("set-source-mute", "@DEFAULT_SOURCE@", "toggle")

    def create_null_sink(self, name):
        self.remove_null_sink(name)
        run_pactl("load-module", "module-null-sink", f"sink_name={name}",
                  "sink_properties=device.description=AudioHub")

    def remove_null_sink(self, name):
        pattern = re.compile(rf"sink_name={re.escape(name)}(\s|$)")
        for m in _modules():
            if m.get("name") == "module-null-sink" and pattern.search(m.get("argument") or ""):
                run_pactl("unload-module", str(m["index"]))

    def link(self, source_id, sink_id, latency_ms):
        # 接続の印（sink_input_properties）を付け、起動時に確実に外せるようにする
        out = run_pactl("load-module", "module-loopback", f"source={source_id}", f"sink={sink_id}",
                        f"latency_msec={int(latency_ms)}",
                        f"sink_input_properties=application.name={OUR_MARK}")
        return out.strip()

    def unlink(self, handle):
        try:
            run_pactl("unload-module", handle)
        except BackendError:
            pass  # 既に無い場合は無視する

    def list_streams(self):
        check_pactl_version()
        sinks = json.loads(run_pactl("-f", "json", "list", "sinks") or "[]")
        return parse_pactl_sink_inputs(run_pactl("-f", "json", "list", "sink-inputs"), sink_index_map(sinks))

    def set_stream_volume(self, stream_id, volume):
        run_pactl("set-sink-input-volume", stream_id, _pct(volume))

    def set_stream_mute(self, stream_id, muted):
        run_pactl("set-sink-input-mute", stream_id, "1" if muted else "0")

    def move_stream(self, stream_id, sink_id):
        run_pactl("move-sink-input", stream_id, sink_id)

    def cleanup_session(self):
        """前回の AudioHub が作った接続（印付き・仮想デバイス名を含むもの）を外す。"""
        for m in _modules():
            arg = m.get("argument") or ""
            if m.get("name") in OUR_MODULES and (OUR_MARK in arg or OUR_PREFIX in arg):
                try:
                    run_pactl("unload-module", str(m["index"]))
                except BackendError:
                    pass
