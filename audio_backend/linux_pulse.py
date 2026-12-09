"""Linux の PulseAudio 互換 API（pactl）を使う実装。PipeWire の pipewire-pulse 上でも動く。"""
import json
import shutil
import subprocess

from audio_backend.base import AudioBackend, BackendError, OutputDevice, clamp01

IGNORED_PREFIX = "audiohub_"  # 自分で作った結合シンク・EQ シンクは一覧に出さない


def run_pactl(*args: str) -> str:
    if not shutil.which("pactl"):
        raise BackendError("pactl が見つかりません（pulseaudio-utils または pipewire-pulse を入れてください）")
    try:
        result = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=10, check=True)
    except subprocess.CalledProcessError as e:
        raise BackendError(e.stderr.strip() or str(e)) from e
    except subprocess.TimeoutExpired as e:
        raise BackendError("pactl の応答がありません") from e
    return result.stdout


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


def parse_pactl_sinks(sinks_json: str, default_name: str) -> list:
    """`pactl -f json list sinks` の出力を OutputDevice の一覧にする（純粋関数なのでテストしやすい）。"""
    result = []
    for s in json.loads(sinks_json or "[]"):
        name = s.get("name", "")
        if not name or name.startswith(IGNORED_PREFIX):
            continue
        levels = [v for v in (_channel_percent(ch.get("value_percent")) for ch in s.get("volume", {}).values())
                  if v is not None]
        volume = (sum(levels) / len(levels)) / 100 if levels else 1.0
        result.append(OutputDevice(
            device_id=name,
            name=s.get("description") or name,
            connection_type=connection_from_props(s.get("properties", {})),
            is_default=(name == default_name),
            volume=clamp01(volume),
            muted=bool(s.get("mute", False)),
        ))
    return result


class LinuxPulseBackend(AudioBackend):
    name = "pulse"
    supports_combine = True

    def list_outputs(self):
        default_name = run_pactl("get-default-sink").strip()
        return parse_pactl_sinks(run_pactl("-f", "json", "list", "sinks"), default_name)

    def set_volume(self, device_id, volume):
        run_pactl("set-sink-volume", device_id, f"{round(clamp01(volume) * 100)}%")

    def set_mute(self, device_id, muted):
        run_pactl("set-sink-mute", device_id, "1" if muted else "0")

    def set_default(self, device_id):
        run_pactl("set-default-sink", device_id)

    def create_combined_sink(self, name, device_ids):
        self.remove_combined_sink(name)
        run_pactl("load-module", "module-combine-sink", f"sink_name={name}", "slaves=" + ",".join(device_ids))
        return name

    def remove_combined_sink(self, name):
        """前回の起動で作った結合シンクも、引数の sink_name で探して外す。"""
        modules = json.loads(run_pactl("-f", "json", "list", "modules") or "[]")
        for m in modules:
            if m.get("name") == "module-combine-sink" and f"sink_name={name}" in m.get("argument", ""):
                run_pactl("unload-module", str(m["index"]))
