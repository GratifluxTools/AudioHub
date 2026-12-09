"""Linux の PipeWire 実装。Pulse 互換の操作に加えて、EQ を filter-chain の設定ファイルとして書き出す。
書き出した設定は PipeWire の再起動後に有効になる（アプリを閉じても OS 側で適用され続ける）。"""
import os

from audio_backend.linux_pulse import LinuxPulseBackend
from dsp_engine import pipewire_filter_chain_conf


class LinuxPipeWireBackend(LinuxPulseBackend):
    name = "pipewire"
    supports_eq = True

    @staticmethod
    def conf_path() -> str:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        return os.path.join(base, "pipewire", "pipewire.conf.d", "audiohub-eq.conf")

    def apply_eq(self, bands, preamp_db):
        text = pipewire_filter_chain_conf(bands, preamp_db)
        path = self.conf_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
        return path
