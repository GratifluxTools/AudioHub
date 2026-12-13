"""Linux の PipeWire 実装。Pulse 互換の操作に加えて、EQ と入力処理を filter-chain の設定として書き出す。
設定の反映には PipeWire の再起動が必要（systemctl --user restart）。"""
import os
import subprocess

from audio_backend.base import BackendError
from audio_backend.linux_pulse import LinuxPulseBackend
from dsp_engine import find_ladspa_plugin, input_chain_conf, pipewire_filter_chain_conf, RNNOISE_FILE


class LinuxPipeWireBackend(LinuxPulseBackend):
    name = "pipewire"
    supports_eq = True
    supports_input_dsp = True

    @staticmethod
    def conf_dir() -> str:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        return os.path.join(base, "pipewire", "pipewire.conf.d")

    def _conf_path(self, name: str) -> str:
        return os.path.join(self.conf_dir(), f"{name}.conf")

    def _write(self, name: str, text: str) -> str:
        path = self._conf_path(name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
        return path

    def apply_eq(self, bands, preamp_db):
        return self._write("audiohub-eq", pipewire_filter_chain_conf(bands, preamp_db))

    def apply_input_chain(self, name, source_id, params):
        plugin = None
        if params.get("noise_suppression"):
            plugin = find_ladspa_plugin(RNNOISE_FILE)
            if plugin is None:
                raise BackendError("ノイズ抑制（librnnoise）が見つかりません。librnnoise の LADSPA プラグインを導入してください。")
        self._write(name, input_chain_conf(name, source_id, params, rnnoise_path=plugin))
        return f"{name}_output"

    def remove_input_chain(self, name):
        try:
            os.remove(self._conf_path(name))
        except FileNotFoundError:
            pass

    def restart_audio_server(self):
        try:
            subprocess.run(["systemctl", "--user", "restart", "pipewire", "pipewire-pulse", "wireplumber"],
                           check=True, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            detail = getattr(e, "stderr", "") or str(e)
            raise BackendError(f"PipeWire の再起動に失敗しました: {str(detail).strip()}") from e
