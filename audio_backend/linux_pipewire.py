"""Linux の PipeWire 実装。Pulse 互換の操作に加えて、EQ と入力処理の設定ファイル（filter-chain）を扱う。
設定の反映には PipeWire の再起動が必要（systemctl --user restart）。"""
import os
import subprocess

from audio_backend.base import BackendError
from audio_backend.linux_pulse import LinuxPulseBackend
from dsp_engine import find_ladspa_plugin, INPUT_PREFIX, RNNOISE_FILE


class LinuxPipeWireBackend(LinuxPulseBackend):
    name = "pipewire"
    supports_eq = True
    supports_input_dsp = True

    @staticmethod
    def conf_dir() -> str:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        return os.path.join(base, "pipewire", "pipewire.conf.d")

    def _path(self, name: str) -> str:
        return os.path.join(self.conf_dir(), f"{name}.conf")

    def _read(self, name):
        try:
            with open(self._path(name), encoding="utf-8") as fh:
                return fh.read()
        except FileNotFoundError:
            return None

    def conf_pending(self, name, text):
        return self._read(name) != text

    def write_conf(self, name, text):
        path = self._path(name)
        if text is None:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)

    def list_confs(self):
        try:
            files = os.listdir(self.conf_dir())
        except FileNotFoundError:
            return []
        return [f[:-5] for f in files if f.endswith(".conf") and (f.startswith(INPUT_PREFIX)
                                                                  or f.startswith("audiohub-out-eq"))]

    def rnnoise_plugin(self):
        return find_ladspa_plugin(RNNOISE_FILE)

    def restart_audio_server(self):
        try:
            subprocess.run(["systemctl", "--user", "restart", "pipewire", "pipewire-pulse", "wireplumber"],
                           check=True, capture_output=True, text=True, timeout=60,
                           env={**os.environ, "LC_ALL": "C"})
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            detail = getattr(e, "stderr", "") or str(e)
            raise BackendError(f"PipeWire の再起動に失敗しました: {str(detail).strip()}") from e
