"""OS ごとのオーディオ制御を選んで返す。対応が無い環境では MemoryBackend（何もしない・テスト用）になる。"""
import shutil
import sys

from audio_backend.base import AudioBackend, BackendError, MemoryBackend, OutputDevice, Unsupported


def create_backend() -> AudioBackend:
    if sys.platform == "win32":
        from audio_backend.windows_wasapi import WindowsBackend
        return WindowsBackend()
    if sys.platform.startswith("linux"):
        if shutil.which("pw-cli"):
            from audio_backend.linux_pipewire import LinuxPipeWireBackend
            return LinuxPipeWireBackend()
        if shutil.which("pactl"):
            from audio_backend.linux_pulse import LinuxPulseBackend
            return LinuxPulseBackend()
    return MemoryBackend()


__all__ = ["AudioBackend", "BackendError", "MemoryBackend", "OutputDevice", "Unsupported", "create_backend"]
