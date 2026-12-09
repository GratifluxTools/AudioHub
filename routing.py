"""出力セットの検証と適用。Bluetooth の 1 セット 1 台制限・音量の掛け算・遅延補正の計算を担当する。"""
from audio_backend.base import clamp01

SET_SINK_NAME = "audiohub_set"  # 複数台出力時に作る結合シンクの名前
MAX_BLUETOOTH_PER_SET = 1


class RoutingError(Exception):
    """理由コード（例: bluetooth_limit）を持つ例外。表示はコードに対応する文言で行う。"""


def effective_volume(master: float, member_volume: float) -> float:
    return clamp01(float(master) * float(member_volume))


def check_members(members: list, connection_of: dict) -> None:
    seen = set()
    bluetooth = 0
    for m in members:
        device_id = m["device_id"]
        if device_id in seen:
            raise RoutingError("duplicate")
        seen.add(device_id)
        if connection_of.get(device_id) == "bluetooth":
            bluetooth += 1
    if bluetooth > MAX_BLUETOOTH_PER_SET:
        raise RoutingError("bluetooth_limit")


def delay_compensation(delays: dict) -> dict:
    """各デバイスに足すべき遅延（ms）。最も遅いデバイスに他を合わせる。"""
    if not delays:
        return {}
    slowest = max(delays.values())
    return {k: round(slowest - v, 3) for k, v in delays.items()}


def activate_set(db, backend, set_id: int) -> str:
    """セットを適用する。戻り値は既定になったシンク名。"""
    data = db.get_set(set_id)
    if data is None:
        raise RoutingError("not_found")
    members = data["members"]
    if not members:
        raise RoutingError("empty")
    check_members(members, db.connection_types())
    present = {d.device_id for d in backend.list_outputs()}
    if any(m["device_id"] not in present for m in members):
        raise RoutingError("device_missing")

    backend.remove_combined_sink(SET_SINK_NAME)
    if len(members) == 1:
        target = members[0]["device_id"]
    else:
        target = backend.create_combined_sink(SET_SINK_NAME, [m["device_id"] for m in members])
    for m in members:
        backend.set_volume(m["device_id"], effective_volume(data["master_volume"], m["volume"]))
        backend.set_mute(m["device_id"], bool(m["is_muted"]))
    backend.set_default(target)
    db.set_active(set_id)
    return target
