"""EQ・入力処理の計算と、PipeWire（filter-chain）用の設定の生成。
PipeWire の filter-chain は「チャンネルごとのノード」で組む。出力 EQ はステレオ（FL/FR）の2系統、
マイクの処理はモノラル（MONO）の1系統にする。"""
import math
import os

BAND_FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
BAND_FREQS_31 = [20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800,
                 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000]
DEFAULT_Q = 1.41
Q_31 = 4.3
GAIN_LIMIT = 12.0
RNNOISE_FILE = "librnnoise_ladspa.so"
LADSPA_DIRS = ["/usr/lib/ladspa", "/usr/lib64/ladspa", "/usr/lib/x86_64-linux-gnu/ladspa",
               "/usr/lib/aarch64-linux-gnu/ladspa", "/usr/local/lib/ladspa", "~/.ladspa"]

OUT_EQ_NAME = "audiohub-out-eq"          # 設定ファイル名（出力 EQ）
OUT_EQ_SINK = "audiohub_out_eq_input"    # 出力 EQ の入口（既定の出力にするとここへ送られる）
OUT_EQ_OUT = "audiohub_out_eq_output"    # 出力 EQ の出口（実際の出力へ送る）
INPUT_PREFIX = "audiohub_in_"


def clamp(value, lo, hi) -> float:
    return max(lo, min(hi, float(value)))


def db_to_linear(db: float) -> float:
    return 10 ** (float(db) / 20)


def make_bands(gains, freqs=BAND_FREQS, q=DEFAULT_Q) -> list:
    if len(gains) != len(freqs):
        raise ValueError("band_count")
    return [{"freq": float(f), "q": float(q), "gain": clamp(g, -GAIN_LIMIT, GAIN_LIMIT)}
            for f, g in zip(freqs, gains)]


def validate_bands(bands) -> None:
    if not bands or len(bands) > 31:
        raise ValueError("band_count")
    for b in bands:
        if not 20 <= b["freq"] <= 20000:
            raise ValueError("freq")
        if not 0.1 <= b["q"] <= 10:
            raise ValueError("q")
        if not -24 <= b["gain"] <= 24:
            raise ValueError("gain")


def auto_preamp(bands) -> float:
    boost = max([0.0] + [b["gain"] for b in bands])
    return round(-boost, 1) or 0.0  # -0.0 を避ける


def detect_mode(bands) -> str:
    """バンドの並びから表示モードを決める。標準の 10／31 バンド配置なら、その表示に合わせる。"""
    freqs = [b["freq"] for b in bands]
    qs = {round(b["q"], 2) for b in bands}
    if len(freqs) == 10 and all(abs(a - b) < 0.01 for a, b in zip(freqs, BAND_FREQS)) and qs == {round(DEFAULT_Q, 2)}:
        return "10"
    if len(freqs) == 31 and all(abs(a - b) < 0.01 for a, b in zip(freqs, BAND_FREQS_31)) and qs == {round(Q_31, 2)}:
        return "31"
    return "param"


def resample_gains(bands, freqs) -> list:
    if not bands:
        return [0.0] * len(freqs)
    return [min(bands, key=lambda b: abs(math.log(b["freq"]) - math.log(f)))["gain"] for f in freqs]


def find_ladspa_plugin(filename: str, dirs=LADSPA_DIRS):
    for d in dirs:
        path = os.path.join(os.path.expanduser(d), filename)
        if os.path.exists(path):
            return path
    return None


def _esc(value) -> str:
    return str(value).replace('"', "")


def _ind(lines, n=20) -> str:
    return "\n".join(" " * n + line for line in lines)


def _bq(name, freq, q, gain) -> str:
    return (f'{{ type = builtin name = {name} label = bq_peaking '
            f'control = {{ "Freq" = {freq:.1f} "Q" = {q:.2f} "Gain" = {gain:.2f} }} }}')


def _module(description, channels, position, nodes, links, inputs, outputs, capture, playback, extra=()):
    extra_lines = "".join(f"            {line}\n" for line in extra)
    return f'''context.modules = [
    {{
        name = libpipewire-module-filter-chain
        args = {{
            node.description = "{description}"
            media.name = "{description}"
            audio.channels = {channels}
            audio.position = [ {position} ]
{extra_lines}            filter.graph = {{
                nodes = [
{_ind(nodes)}
                ]
                links = [
{_ind(links)}
                ]
                inputs = [ {", ".join(inputs)} ]
                outputs = [ {", ".join(outputs)} ]
            }}
            capture.props = {{
{_ind(capture, 16)}
            }}
            playback.props = {{
{_ind(playback, 16)}
            }}
        }}
    }}
]
'''


def output_eq_conf(bands, preamp_db, target: str) -> str:
    """出力 EQ（ステレオ）。OUT_EQ_SINK に来た音を EQ して target（出力名）へ送る。"""
    validate_bands(bands)
    mult = db_to_linear(preamp_db)
    nodes, links, inputs, outputs = [], [], [], []
    for ch in ("l", "r"):
        pre = f"preamp_{ch}"
        nodes.append(f'{{ type = builtin name = {pre} label = linear control = {{ "Mult" = {mult:.4f} }} }}')
        inputs.append(f'"{pre}:In"')
        prev = pre
        for i, b in enumerate(bands):
            cur = f"eq_{ch}{i}"
            nodes.append(_bq(cur, b["freq"], b["q"], b["gain"]))
            links.append(f'{{ output = "{prev}:Out" input = "{cur}:In" }}')
            prev = cur
        outputs.append(f'"{prev}:Out"')
    return _module("AudioHub EQ", 2, "FL, FR", nodes, links, inputs, outputs,
                   capture=[f'node.name = "{OUT_EQ_SINK}"', "media.class = Audio/Sink"],
                   playback=[f'node.name = "{OUT_EQ_OUT}"', "node.passive = true",
                             f'target.object = "{_esc(target)}"'])


def input_chain_conf(name: str, source_id: str, params: dict, rnnoise_path=None) -> str:
    """マイクの処理チェーン（モノラル）。source_id を受け、処理後の音を {name}_output（仮想マイク）として出す。
    params: gain_db, highpass_hz（0 で無効）, noise_suppression（bool）, eq_bands（任意）。"""
    nodes, chain = [], []  # chain: (ノード名, 入力ポート, 出力ポート)

    def add(node, text, in_port="In", out_port="Out"):
        nodes.append(text)
        chain.append((node, in_port, out_port))

    hp = float(params.get("highpass_hz") or 0)
    if hp > 0:
        add("hp", f'{{ type = builtin name = hp label = bq_highpass control = {{ "Freq" = {hp:.1f} "Q" = 0.71 }} }}')
    gain = float(params.get("gain_db") or 0)
    add("gain", f'{{ type = builtin name = gain label = linear control = {{ "Mult" = {db_to_linear(gain):.4f} }} }}')
    for i, b in enumerate(params.get("eq_bands") or []):
        add(f"eq{i}", _bq(f"eq{i}", b["freq"], b["q"], b["gain"]))
    ns = bool(params.get("noise_suppression"))
    if ns:
        if not rnnoise_path:
            raise ValueError("rnnoise_missing")
        # RNNoise（LADSPA）のポート名は Input / Output。48kHz 固定で動くので audio.rate を指定する
        add("ns", f'{{ type = ladspa name = ns plugin = "{rnnoise_path}" label = noise_suppressor_mono '
                  f'control = {{ "VAD Threshold (%)" = 50.0 "VAD Grace Period (ms)" = 200 '
                  f'"Retroactive VAD Grace (ms)" = 0 }} }}', "Input", "Output")
    links = [f'{{ output = "{a}:{ao}" input = "{b}:{bi}" }}' for (a, _, ao), (b, bi, _) in zip(chain, chain[1:])]
    inputs = [f'"{chain[0][0]}:{chain[0][1]}"']
    outputs = [f'"{chain[-1][0]}:{chain[-1][2]}"']
    capture = [f'node.name = "{_esc(name)}_input"', "node.passive = true",
               f'target.object = "{_esc(source_id)}"']
    playback = [f'node.name = "{_esc(name)}_output"', "media.class = Audio/Source"]
    extra = ["audio.rate = 48000"] if ns else []
    return _module(_esc(name), 1, "MONO", nodes, links, inputs, outputs, capture, playback, extra)
