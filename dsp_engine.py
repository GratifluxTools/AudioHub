"""EQ・入力処理の計算と、PipeWire（filter-chain）用の設定ファイル生成。"""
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


def clamp(value, lo, hi) -> float:
    return max(lo, min(hi, float(value)))


def db_to_linear(db: float) -> float:
    return 10 ** (float(db) / 20)


def make_bands(gains, freqs=BAND_FREQS, q=DEFAULT_Q) -> list:
    """ゲインの並びからバンド定義（freq/q/gain）を作る。"""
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
    """最も持ち上げるバンドの分だけ下げ、クリッピングを防ぐプリアンプ値（dB）。"""
    boost = max([0.0] + [b["gain"] for b in bands])
    return round(-boost, 1) or 0.0  # -0.0 を避ける


def resample_gains(bands, freqs) -> list:
    """別の周波数配置へ変換する。各周波数に、対数的に最も近いバンドのゲインを使う。"""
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


def pipewire_filter_chain_conf(bands, preamp_db, node_name="audiohub_eq", description="AudioHub EQ") -> str:
    """出力の EQ 用 filter-chain 設定。"""
    validate_bands(bands)
    mult = db_to_linear(preamp_db)
    nodes = ['                    { type = builtin name = preamp label = linear '
             f'control = {{ "Mult" = {mult:.4f} }} }}']
    links = []
    prev = "preamp:Out"
    for i, b in enumerate(bands):
        nodes.append(f'                    {{ type = builtin name = eq{i} label = bq_peaking '
                     f'control = {{ "Freq" = {b["freq"]:.1f} "Q" = {b["q"]:.2f} "Gain" = {b["gain"]:.2f} }} }}')
        links.append(f'                    {{ output = "{prev}" input = "eq{i}:In" }}')
        prev = f"eq{i}:Out"
    return f'''context.modules = [
    {{
        name = libpipewire-module-filter-chain
        args = {{
            node.description = "{description}"
            media.name = "{description}"
            filter.graph = {{
                nodes = [
{chr(10).join(nodes)}
                ]
                links = [
{chr(10).join(links)}
                ]
                inputs = [ "preamp:In" ]
                outputs = [ "{prev}" ]
            }}
            capture.props = {{
                node.name = "{node_name}_input"
                media.class = Audio/Sink
            }}
            playback.props = {{
                node.name = "{node_name}_output"
                node.passive = true
            }}
        }}
    }}
]
'''


def input_chain_conf(name: str, source_id: str, params: dict, rnnoise_path=None) -> str:
    """入力の処理チェーン。source_id のマイクを受け、処理後の音を仮想マイク（{name}_output）として出す。
    params: gain_db, highpass_hz (0 で無効), noise_suppression (bool), eq_bands (任意)。"""
    nodes, order = [], []

    def add(node, text):
        nodes.append(f"                    {text}")
        order.append(node)

    hp = float(params.get("highpass_hz") or 0)
    if hp > 0:
        add("hp", f'{{ type = builtin name = hp label = bq_highpass control = {{ "Freq" = {hp:.1f} "Q" = 0.71 }} }}')
    gain = float(params.get("gain_db") or 0)
    add("gain", f'{{ type = builtin name = gain label = linear control = {{ "Mult" = {db_to_linear(gain):.4f} }} }}')
    for i, b in enumerate(params.get("eq_bands") or []):
        add(f"eq{i}", f'{{ type = builtin name = eq{i} label = bq_peaking '
                      f'control = {{ "Freq" = {b["freq"]:.1f} "Q" = {b["q"]:.2f} "Gain" = {b["gain"]:.2f} }} }}')
    if params.get("noise_suppression"):
        if not rnnoise_path:
            raise ValueError("rnnoise_missing")
        add("ns", f'{{ type = ladspa name = ns plugin = "{rnnoise_path}" label = noise_suppressor_mono '
                  f'control = {{ "VAD Threshold (%)" = 50.0 "VAD Grace Period (ms)" = 200 '
                  f'"Retroactive VAD Grace (ms)" = 0 }} }}')
    links = [f'                    {{ output = "{a}:Out" input = "{b}:In" }}' for a, b in zip(order, order[1:])]
    return f'''context.modules = [
    {{
        name = libpipewire-module-filter-chain
        args = {{
            node.description = "{_esc(name)}"
            media.name = "{_esc(name)}"
            filter.graph = {{
                nodes = [
{chr(10).join(nodes)}
                ]
                links = [
{chr(10).join(links)}
                ]
                inputs = [ "{order[0]}:In" ]
                outputs = [ "{order[-1]}:Out" ]
            }}
            capture.props = {{
                node.name = "{_esc(name)}_input"
                media.class = Audio/Sink
                target.object = "{_esc(source_id)}"
            }}
            playback.props = {{
                node.name = "{_esc(name)}_output"
                media.class = Audio/Source
            }}
        }}
    }}
]
'''
