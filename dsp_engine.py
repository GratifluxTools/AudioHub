"""EQ の計算と、PipeWire（filter-chain）用の設定ファイル生成。"""

BAND_FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
DEFAULT_Q = 1.41
GAIN_LIMIT = 12.0


def clamp(value, lo, hi) -> float:
    return max(lo, min(hi, float(value)))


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


def pipewire_filter_chain_conf(bands, preamp_db, node_name="audiohub_eq", description="AudioHub EQ") -> str:
    """PipeWire の filter-chain 設定（conf.d に置く形式）を文字列で返す。"""
    validate_bands(bands)
    mult = 10 ** (float(preamp_db) / 20)
    nodes = ['                    { type = builtin name = preamp label = linear '
             f'control = {{ "Mult" = {mult:.4f} }} }}']
    links = []
    prev = "preamp:Out"
    for i, b in enumerate(bands):
        nodes.append(f'                    {{ type = builtin name = eq{i} label = bq_peaking '
                     f'control = {{ "Freq" = {b["freq"]:.1f} "Q" = {b["q"]:.2f} "Gain" = {b["gain"]:.2f} }} }}')
        links.append(f'                    {{ output = "{prev}" input = "eq{i}:In" }}')
        prev = f"eq{i}:Out"
    node_block = "\n".join(nodes)
    link_block = "\n".join(links)
    return f'''context.modules = [
    {{
        name = libpipewire-module-filter-chain
        args = {{
            node.description = "{description}"
            media.name = "{description}"
            filter.graph = {{
                nodes = [
{node_block}
                ]
                links = [
{link_block}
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
