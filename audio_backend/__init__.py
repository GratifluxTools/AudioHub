"""OS ごとのオーディオ制御を選んで返す。
Linux は「今動いているサーバー」で判定する（pw-cli の有無だけでは判定しない）。"""
import shutil
import sys

from audio_backend.base import AudioBackend, BackendError, MemoryBackend, OutputDevice, Unsupported


def create_backend() -> AudioBackend:
    if sys.platform == "win32":
        from audio_backend.windows_wasapi import WindowsBackend
        return WindowsBackend()
    if sys.platform.startswith("linux") and shutil.which("pactl"):
        from linux_setup import detect_running_server, PIPEWIRE
        server = detect_running_server()
        if server == PIPEWIRE or (server is None and shutil.which("pw-cli")):
            from audio_backend.linux_pipewire import LinuxPipeWireBackend
            return LinuxPipeWireBackend()
        from audio_backend.linux_pulse import LinuxPulseBackend
        return LinuxPulseBackend()
    return MemoryBackend()


__all__ = ["AudioBackend", "BackendError", "MemoryBackend", "OutputDevice", "Unsupported", "create_backend"]
