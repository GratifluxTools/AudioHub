"""Linux の音声基盤（PipeWire / PulseAudio）の検出と、不足パッケージの導入支援。
サイズ見積もりとインストールは、配布版ごとのパッケージ管理ツール（apt・dnf・pacman・zypper）を使う。"""
import os
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass

PIPEWIRE = "pipewire"
PULSEAUDIO = "pulseaudio"


@dataclass(frozen=True)
class SetupOption:
    key: str
    title: str
    description: str
    packages: dict  # パッケージ管理ツール名 -> パッケージ名の一覧


SETUP_OPTIONS = [
    SetupOption(PIPEWIRE, "PipeWire", "現在の標準。EQ・入力処理・低遅延の同時出力に対応します。", {
        "apt": ["pipewire", "pipewire-bin", "pipewire-pulse", "wireplumber", "pulseaudio-utils"],
        "dnf": ["pipewire", "pipewire-utils", "pipewire-pulseaudio", "wireplumber", "pulseaudio-utils"],
        "pacman": ["pipewire", "pipewire-pulse", "wireplumber", "libpulse"],
        "zypper": ["pipewire", "pipewire-tools", "pipewire-pulseaudio", "wireplumber", "pulseaudio-utils"],
    }),
    SetupOption(PULSEAUDIO, "PulseAudio", "従来の方式。一覧・音量・同時出力・ミキサーに対応します（EQ と入力処理は使えません）。", {
        "apt": ["pulseaudio", "pulseaudio-utils"],
        "dnf": ["pulseaudio", "pulseaudio-utils"],
        "pacman": ["pulseaudio", "libpulse"],
        "zypper": ["pulseaudio", "pulseaudio-utils"],
    }),
]

FAMILY_BY_ID = {
    "ubuntu": "apt", "debian": "apt", "linuxmint": "apt", "pop": "apt", "raspbian": "apt",
    "fedora": "dnf", "rhel": "dnf", "centos": "dnf",
    "arch": "pacman", "manjaro": "pacman",
    "opensuse-tumbleweed": "zypper", "opensuse-leap": "zypper", "opensuse": "zypper", "suse": "zypper",
}

UNITS = {"B": 1, "kB": 1000, "KB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3,
         "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}


# ---------- 配布版・実行中のサーバーの検出 ----------
def parse_os_release(text: str) -> dict:
    info = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            info[key.strip()] = value.strip().strip('"')
    return info


def family_from_os_release(info: dict):
    ids = [info.get("ID", "")] + info.get("ID_LIKE", "").split()
    for i in ids:
        if i in FAMILY_BY_ID:
            return FAMILY_BY_ID[i]
    return None


def detect_family():
    try:
        with open("/etc/os-release", encoding="utf-8") as fh:
            return family_from_os_release(parse_os_release(fh.read()))
    except OSError:
        return None


def parse_pactl_server(info_text: str):
    m = re.search(r"Server Name:\s*(.+)", info_text or "")
    if not m:
        return None
    name = m.group(1).lower()
    if "pipewire" in name:  # "PulseAudio (on PipeWire …)" は実体が PipeWire
        return PIPEWIRE
    if "pulseaudio" in name:
        return PULSEAUDIO
    return None


def detect_running_server():
    if not shutil.which("pactl"):
        return None
    try:
        out = subprocess.run(["pactl", "info"], capture_output=True, text=True, timeout=5,
                             env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse_pactl_server(out)


def audio_stack_ready() -> bool:
    return shutil.which("pactl") is not None


def recommend(running):
    """(おすすめのキー, 理由)。今動いている方式を優先し、無ければ現在の標準（PipeWire）を勧める。"""
    if running == PULSEAUDIO:
        return PULSEAUDIO, "現在 PulseAudio が動作しているため"
    if running == PIPEWIRE:
        return PIPEWIRE, "現在 PipeWire が動作しているため"
    return PIPEWIRE, "現在の標準的な構成のため"


def ordered_options(recommended_key: str) -> list:
    return sorted(SETUP_OPTIONS, key=lambda o: o.key != recommended_key)


# ---------- サイズの解析 ----------
def parse_size(text: str):
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*([A-Za-z]+)", text or "")
    if not m:
        return None
    number = m.group(1).replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3})+", m.group(1)) else m.group(1).replace(",", ".")
    unit = UNITS.get(m.group(2))
    return None if unit is None else int(float(number) * unit)


def format_bytes(n) -> str:
    if n is None:
        return "不明"
    if n < 1000 ** 2:
        return f"{n / 1000:.0f} kB"
    return f"{n / 1000 ** 2:.1f} MB"


def parse_apt_simulation(text: str):
    """apt-get -s install の出力 → (ダウンロード, インストール後の増加分)。減る場合は負の値。"""
    download = installed = None
    m = re.search(r"Need to get ([^\n]+?) of archives", text)
    if m:
        download = parse_size(m.group(1))
    elif "0 B of archives" in text or "Need to get 0 B" in text:
        download = 0
    m = re.search(r"After this operation, ([^\n]+?) of additional disk space will be used", text)
    if m:
        installed = parse_size(m.group(1))
    else:
        m = re.search(r"After this operation, ([^\n]+?) disk space will be freed", text)
        if m:
            size = parse_size(m.group(1))
            installed = -size if size is not None else None
    return download, installed


def parse_dnf_summary(text: str):
    d = re.search(r"Total download size:\s*([^\n]+)", text)
    i = re.search(r"Installed size:\s*([^\n]+)", text)
    return (parse_size(d.group(1)) if d else None, parse_size(i.group(1)) if i else None)


def parse_zypper_dry_run(text: str):
    d = re.search(r"Overall download size:\s*([^\n]+)", text)
    i = re.search(r"additional\s+([\d.,]+\s*[A-Za-z]+)\s+will be used", text)
    return (parse_size(d.group(1)) if d else None, parse_size(i.group(1)) if i else None)


def parse_pacman_info(text: str):
    """pacman -Si の出力（複数パッケージ分）→ 合計。依存パッケージは含まない概算。"""
    downloads = [parse_size(x) for x in re.findall(r"Download Size\s*:\s*([^\n]+)", text)]
    installs = [parse_size(x) for x in re.findall(r"Installed Size\s*:\s*([^\n]+)", text)]
    dl = sum(v for v in downloads if v is not None) if any(v is not None for v in downloads) else None
    inst = sum(v for v in installs if v is not None) if any(v is not None for v in installs) else None
    return dl, inst


def _run(argv, timeout=60) -> str:
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                                env={**os.environ, "LC_ALL": "C"})
        return (result.stdout or "") + "\n" + (result.stderr or "")
    except (OSError, subprocess.TimeoutExpired):
        return ""


def estimate_sizes(family: str, packages: list, runner=_run):
    """(ダウンロード量, インストール後の増加量) をバイトで返す。取得できなければ None。"""
    if family == "apt":
        result = parse_apt_simulation(runner(["apt-get", "-s", "install", "-y", *packages]))
    elif family == "dnf":
        result = parse_dnf_summary(runner(["dnf", "install", "--assumeno", *packages]))
    elif family == "pacman":
        result = parse_pacman_info(runner(["pacman", "-Si", *packages]))
    elif family == "zypper":
        result = parse_zypper_dry_run(runner(["zypper", "--non-interactive", "install", "--dry-run", *packages]))
    else:
        return None
    return None if result == (None, None) else result


# ---------- インストール ----------
def install_shell(family: str, packages: list) -> str:
    pkgs = shlex.join(packages)
    if family == "apt":
        return f"apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y {pkgs}"
    if family == "dnf":
        return f"dnf install -y {pkgs}"
    if family == "pacman":
        return f"pacman -Sy --needed --noconfirm {pkgs}"
    if family == "zypper":
        return f"zypper --non-interactive refresh && zypper --non-interactive install {pkgs}"
    raise ValueError("unsupported family")


def elevated_argv(shell_line: str):
    """管理者権限で実行するコマンド。pkexec（画面にパスワード入力が出る）が無ければ None。"""
    if shutil.which("pkexec"):
        return ["pkexec", "sh", "-c", shell_line]
    return None
