"""出力セット・入力セットの適用。Bluetooth 制限・音量とバランス・遅延補正・マイクのモニターを担当する。"""
import time

from audio_backend.base import BackendError, clamp

SET_SINK_NAME = "audiohub_set"   # 複数台出力時に作る仮想シンク
MAX_BLUETOOTH_PER_SET = 1
BASE_LATENCY_MS = 20             # 同時出力の基準遅延。遅延補正はこれに足される
INPUT_WAIT_SECONDS = 8           # 入力の処理チェーンが現れるまでの待ち時間


class RoutingError(Exception):
    """理由コード（例: bluetooth_limit）を持つ例外。表示はコードに対応する文言で行う。"""


def input_chain_name(set_id: int) -> str:
    return f"audiohub_in_{set_id}"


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


def effective_volume(master: float, member_volume: float) -> float:
    return clamp(float(master) * float(member_volume), 0.0, 1.0)


def channel_volumes(volume: float, balance: float):
    """バランス（-1 左 〜 1 右）を左右それぞれの音量にする。片側はそのままで、反対側を下げる。"""
    b = clamp(balance, -1.0, 1.0)
    return volume * min(1.0, 1.0 - b), volume * min(1.0, 1.0 + b)


def apply_device_levels(backend, device_id: str, volume: float, balance: float = 0.0) -> None:
    if abs(balance) < 1e-6:
        backend.set_volume(device_id, volume)
    else:
        left, right = channel_volumes(volume, balance)
        backend.set_channel_volumes(device_id, left, right)


def delay_compensation(delays: dict) -> dict:
    """各デバイスに足すべき遅延（ms）。最も遅い出力に他を合わせる。"""
    if not delays:
        return {}
    slowest = max(delays.values())
    return {k: round(slowest - v, 3) for k, v in delays.items()}


class RouteRegistry:
    """この起動中に作った接続（ループバック・仮想シンク）を覚えておき、外す時に使う。"""

    def __init__(self, backend):
        self.backend = backend
        self.output_links = []
        self.null_sink = False
        self.input_links = {}  # set_id -> [handle]

    def _unlink_quiet(self, handle):
        try:
            self.backend.unlink(handle)
        except BackendError:
            pass

    def clear_outputs(self):
        for handle in self.output_links:
            self._unlink_quiet(handle)
        self.output_links = []
        if self.null_sink:
            try:
                self.backend.remove_null_sink(SET_SINK_NAME)
            except BackendError:
                pass
            self.null_sink = False

    def clear_input(self, set_id):
        for handle in self.input_links.pop(set_id, []):
            self._unlink_quiet(handle)

    def forget(self):
        """PipeWire の再起動後など、既存の接続が消えた時に使う（解除はしない）。"""
        self.output_links = []
        self.null_sink = False
        self.input_links = {}


def activate_set(db, backend, registry: RouteRegistry, set_id: int) -> str:
    """出力セットを適用する。戻り値は既定になった出力の名前。"""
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

    registry.clear_outputs()
    if len(members) == 1:
        target = members[0]["device_id"]
    else:
        backend.create_null_sink(SET_SINK_NAME)
        registry.null_sink = True
        comp = delay_compensation({m["device_id"]: float(m["delay_ms"]) for m in members})
        for m in members:
            latency = int(round(BASE_LATENCY_MS + comp[m["device_id"]]))
            registry.output_links.append(backend.link(f"{SET_SINK_NAME}.monitor", m["device_id"], latency))
        target = SET_SINK_NAME
    for m in members:
        apply_device_levels(backend, m["device_id"],
                            effective_volume(data["master_volume"], m["volume"]), float(m.get("balance", 0)))
        backend.set_mute(m["device_id"], bool(m["is_muted"]))
    backend.set_default(target)
    db.set_active(set_id)
    return target


def _wait_for_input(backend, source_id: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if source_id in {d.device_id for d in backend.list_inputs()}:
            return True
        time.sleep(0.5)
    return False


def _link_input(registry: RouteRegistry, backend, set_id: int, monitor_source: str, target: str, latency: int):
    if target:
        registry.input_links.setdefault(set_id, []).append(backend.link(monitor_source, target, latency))


def activate_input_set(db, backend, registry: RouteRegistry, set_id: int) -> dict:
    """入力セットを適用する。処理を使う場合は PipeWire を再起動するので、呼び出し側で確認を取ること。"""
    data = db.get_input_set(set_id)
    if data is None:
        raise RoutingError("not_found")
    source = data["source_id"]
    if not source:
        raise RoutingError("source_missing")
    if source not in {d.device_id for d in backend.list_inputs()}:
        raise RoutingError("device_missing")
    target = data["monitor_target"]
    if target and target not in {d.device_id for d in backend.list_outputs()}:
        raise RoutingError("device_missing")

    registry.clear_input(set_id)
    monitor_source, restarted = source, False
    if data["dsp_enabled"]:
        if not backend.supports_input_dsp:
            raise RoutingError("dsp_unsupported")
        eq_bands = []
        if data["eq_preset_id"]:
            preset = db.get_eq_preset(data["eq_preset_id"])
            eq_bands = preset["bands"] if preset else []
        params = {"gain_db": data["gain_db"], "highpass_hz": data["highpass_hz"],
                  "noise_suppression": data["noise_suppression"], "eq_bands": eq_bands}
        try:
            monitor_source = backend.apply_input_chain(input_chain_name(set_id), source, params)
        except ValueError as e:
            raise RoutingError(str(e)) from e
        backend.restart_audio_server()
        restarted = True
        # 再起動で既存の接続は消えている。新しい状態を前提に張り直す
        registry.forget()
        if not _wait_for_input(backend, monitor_source, INPUT_WAIT_SECONDS):
            raise RoutingError("chain_not_ready")
    _link_input(registry, backend, set_id, monitor_source, target, int(data["latency_ms"]))
    db.set_input_active(set_id)
    return {"monitor_source": monitor_source, "restarted": restarted}


def deactivate_input_set(db, backend, registry: RouteRegistry, set_id: int) -> None:
    registry.clear_input(set_id)
    data = db.get_input_set(set_id)
    if data and data["dsp_enabled"]:
        backend.remove_input_chain(input_chain_name(set_id))
    if set_id in db.active_input_set_ids():
        db.set_input_active(None)


def relink_all(db, backend, registry: RouteRegistry, exclude=None) -> list:
    """再起動の後などに、有効な出力セットと入力のモニターを張り直す。失敗は理由の一覧で返す。"""
    problems = []
    active = db.active_set_id()
    if active is not None:
        try:
            activate_set(db, backend, registry, active)
        except (RoutingError, BackendError) as e:
            problems.append(str(e))
    try:
        present = {d.device_id for d in backend.list_inputs()}
    except BackendError as e:
        return problems + [str(e)]
    for set_id in db.active_input_set_ids():
        if set_id == exclude:
            continue
        data = db.get_input_set(set_id)
        monitor = data["source_id"]
        if data["dsp_enabled"]:
            monitor = f"{input_chain_name(set_id)}_output"
            if monitor not in present:
                problems.append(f"{data['name']}: 処理チェーンが見つかりません")
                continue
        try:
            _link_input(registry, backend, set_id, monitor, data["monitor_target"], int(data["latency_ms"]))
        except BackendError as e:
            problems.append(str(e))
    return problems


def restore_session(db, backend, registry: RouteRegistry) -> list:
    """起動時の復元。前回の AudioHub の接続を外してから、有効なセットを張り直す。"""
    problems = []
    try:
        backend.cleanup_session()
    except BackendError as e:
        problems.append(str(e))
    problems += relink_all(db, backend, registry)
    return problems
