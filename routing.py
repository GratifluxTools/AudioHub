"""出力セット・入力セットの適用。Bluetooth 制限・音量とバランス・遅延補正・セットごとの EQ・
マイクのモニターと処理チェーンを担当する。

設定ファイル（EQ・入力処理）の反映には PipeWire の再起動が要る。再起動は接続を消すので、
呼び出し側は事前に確認を取り（*_needs_restart）、適用の後に relink_all で張り直す。"""
import time

from audio_backend.base import BackendError, clamp
from dsp_engine import INPUT_PREFIX, OUT_EQ_NAME, OUT_EQ_SINK, find_ladspa_plugin, input_chain_conf, \
    output_eq_conf, RNNOISE_FILE

SET_SINK_NAME = "audiohub_set"   # 複数台出力時の仮想出力（ここから各機器へ送る）
MAX_BLUETOOTH_PER_SET = 1
BASE_LATENCY_MS = 20
INPUT_WAIT_SECONDS = 8
OUTPUT_WAIT_SECONDS = 15


class RoutingError(Exception):
    """理由コード（例: bluetooth_limit）を持つ例外。表示はコードに対応する文言で行う。"""


def input_chain_name(set_id: int) -> str:
    return f"{INPUT_PREFIX}{set_id}"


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
    """バランス（-1 左 〜 1 右）を左右の音量にする。大きい方が volume になる。"""
    b = clamp(balance, -1.0, 1.0)
    return volume * min(1.0, 1.0 - b), volume * min(1.0, 1.0 + b)


def apply_device_levels(backend, device_id: str, volume: float, balance: float = 0.0) -> None:
    if abs(balance) < 1e-6:
        backend.set_volume(device_id, volume)
    else:
        left, right = channel_volumes(volume, balance)
        backend.set_channel_volumes(device_id, left, right)


def delay_compensation(delays: dict) -> dict:
    if not delays:
        return {}
    slowest = max(delays.values())
    return {k: round(slowest - v, 3) for k, v in delays.items()}


class RouteRegistry:
    """この起動中に作った接続を覚えておき、外す時に使う。"""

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

    def clear_other_inputs(self, keep_id):
        for set_id in list(self.input_links):
            if set_id != keep_id:
                self.clear_input(set_id)

    def forget(self):
        """設定の反映で PipeWire が再起動した後に使う（既存の接続は消えているため解除はしない）。"""
        self.output_links = []
        self.null_sink = False
        self.input_links = {}


# ---------- 出力セット ----------
def _set_target(members: list) -> str:
    return SET_SINK_NAME if len(members) > 1 else members[0]["device_id"]


def _set_eq_text(db, backend, data, target):
    """セットの EQ 設定ファイルの内容。EQ が無ければ None。"""
    if not data["eq_preset_id"]:
        return None
    preset = db.get_eq_preset(data["eq_preset_id"])
    if preset is None:
        return None
    if not backend.supports_eq:
        raise RoutingError("eq_unsupported")
    return output_eq_conf(preset["bands"], preset["preamp_db"], target)


def set_needs_restart(db, backend, set_id: int) -> bool:
    data = db.get_set(set_id)
    if data is None or not data["members"]:
        return False
    target = _set_target(data["members"])
    return backend.conf_pending(OUT_EQ_NAME, _set_eq_text(db, backend, data, target))


def _present_outputs(backend) -> set:
    try:
        return {d.device_id for d in backend.list_outputs()}
    except BackendError:
        return set()


def _wait_until(check, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.5)
    return check()


def activate_set(db, backend, registry: RouteRegistry, set_id: int, allow_restart: bool = True) -> dict:
    """出力セットを適用する。戻り値の restarted は、PipeWire を再起動したかどうか。
    再起動した場合は、機器と出力 EQ の出口が現れるのを待ってから接続する。"""
    data = db.get_set(set_id)
    if data is None:
        raise RoutingError("not_found")
    members = data["members"]
    if not members:
        raise RoutingError("empty")
    check_members(members, db.connection_types())
    if any(m["device_id"] not in _present_outputs(backend) for m in members):
        raise RoutingError("device_missing")

    if len(members) > 1 and not backend.supports_links:
        raise RoutingError("multi_unsupported")
    target = _set_target(members)
    text = _set_eq_text(db, backend, data, target)
    restart = backend.conf_pending(OUT_EQ_NAME, text)
    if restart and not allow_restart:
        raise RoutingError("restart_needed")

    registry.clear_outputs()
    if restart:
        backend.write_conf(OUT_EQ_NAME, text)
        backend.restart_audio_server()
        registry.forget()
        wanted = {m["device_id"] for m in members}
        if text is not None:
            wanted.add(OUT_EQ_SINK)
        if not _wait_until(lambda: wanted <= _present_outputs(backend), OUTPUT_WAIT_SECONDS):
            raise RoutingError("output_not_ready")
    if len(members) > 1:
        backend.create_null_sink(SET_SINK_NAME)
        registry.null_sink = True
        comp = delay_compensation({m["device_id"]: float(m["delay_ms"]) for m in members})
        for m in members:
            latency = int(round(BASE_LATENCY_MS + comp[m["device_id"]]))
            registry.output_links.append(backend.link(f"{SET_SINK_NAME}.monitor", m["device_id"], latency))
    for m in members:
        apply_device_levels(backend, m["device_id"],
                            effective_volume(data["master_volume"], m["volume"]), float(m.get("balance", 0)))
        backend.set_mute(m["device_id"], bool(m["is_muted"]))
    switched = False
    if backend.supports_set_default:
        backend.set_default(OUT_EQ_SINK if text is not None else target)
        switched = True
    db.set_active(set_id)
    return {"restarted": restart, "default_switched": switched}


# ---------- 入力セット ----------
def _input_text(db, backend, data, set_id):
    if not data["dsp_enabled"]:
        return None
    if not backend.supports_input_dsp:
        raise RoutingError("dsp_unsupported")
    eq_bands = []
    if data["eq_preset_id"]:
        preset = db.get_eq_preset(data["eq_preset_id"])
        eq_bands = preset["bands"] if preset else []
    params = {"gain_db": data["gain_db"], "highpass_hz": data["highpass_hz"],
              "noise_suppression": data["noise_suppression"], "eq_bands": eq_bands}
    plugin = backend.rnnoise_plugin() if data["noise_suppression"] else None
    if plugin is None and data["noise_suppression"]:
        plugin = find_ladspa_plugin(RNNOISE_FILE)
    try:
        return input_chain_conf(input_chain_name(set_id), data["source_id"], params, rnnoise_path=plugin)
    except ValueError as e:
        raise RoutingError(str(e)) from e


def input_changes(db, backend, set_id: int) -> list:
    """入力セットを適用するために書き換える設定の一覧 [(名前, 内容 or None)]。"""
    data = db.get_input_set(set_id)
    if data is None:
        raise RoutingError("not_found")
    if not data["source_id"]:
        raise RoutingError("source_missing")
    own = input_chain_name(set_id)
    changes = []
    # 使わなくなった他の処理チェーンは外す（仮想マイクが残らないように）
    for name in backend.list_confs():
        if name.startswith(INPUT_PREFIX) and name != own and backend.conf_pending(name, None):
            changes.append((name, None))
    text = _input_text(db, backend, data, set_id)
    if backend.conf_pending(own, text):
        changes.append((own, text))
    return changes


def input_needs_restart(db, backend, set_id: int) -> bool:
    return bool(input_changes(db, backend, set_id))


def input_stop_needs_restart(backend, set_id: int) -> bool:
    return backend.conf_pending(input_chain_name(set_id), None)


def _present_inputs(backend) -> set:
    """再起動直後は pactl が接続を拒否することがあるので、失敗は「まだ無い」として扱う。"""
    try:
        return {d.device_id for d in backend.list_inputs()}
    except BackendError:
        return set()


def _active_outputs_ready(db, backend) -> bool:
    """有効な出力セットの機器が、すべて戻っているか。"""
    set_id = db.active_set_id()
    if set_id is None:
        return True
    data = db.get_set(set_id)
    wanted = {m["device_id"] for m in (data["members"] if data else [])}
    return wanted <= _present_outputs(backend)


def _link_input(registry, backend, set_id, monitor, target, latency):
    if target:
        registry.input_links.setdefault(set_id, []).append(backend.link(monitor, target, latency))


def activate_input_set(db, backend, registry: RouteRegistry, set_id: int, allow_restart: bool = True) -> dict:
    data = db.get_input_set(set_id)
    if data is None:
        raise RoutingError("not_found")
    if not data["source_id"]:
        raise RoutingError("source_missing")
    if data["source_id"] not in {d.device_id for d in backend.list_inputs()}:
        raise RoutingError("device_missing")
    target = data["monitor_target"]
    if target and target not in {d.device_id for d in backend.list_outputs()}:
        raise RoutingError("device_missing")

    changes = input_changes(db, backend, set_id)
    if changes and not allow_restart:
        raise RoutingError("restart_needed")
    registry.clear_other_inputs(set_id)
    registry.clear_input(set_id)
    restarted = False
    if changes:
        for name, text in changes:
            backend.write_conf(name, text)
        backend.restart_audio_server()
        registry.forget()
        restarted = True
    monitor = f"{input_chain_name(set_id)}_output" if data["dsp_enabled"] else data["source_id"]
    if data["dsp_enabled"] and not _wait_until(lambda: monitor in _present_inputs(backend), INPUT_WAIT_SECONDS):
        raise RoutingError("chain_not_ready")
    if restarted and not _wait_until(lambda: _active_outputs_ready(db, backend)
                                     and (not target or target in _present_outputs(backend)), OUTPUT_WAIT_SECONDS):
        raise RoutingError("output_not_ready")
    _link_input(registry, backend, set_id, monitor, target, int(data["latency_ms"]))
    db.set_input_active(set_id)  # 入力は一度に1つだけ有効にする
    return {"monitor_source": monitor, "restarted": restarted}


def deactivate_input_set(db, backend, registry: RouteRegistry, set_id: int, allow_restart: bool = True) -> dict:
    registry.clear_input(set_id)
    own = input_chain_name(set_id)
    restarted = False
    if backend.conf_pending(own, None):
        if not allow_restart:
            raise RoutingError("restart_needed")
        backend.write_conf(own, None)
        backend.restart_audio_server()
        registry.forget()
        restarted = True
        # 出力セットの機器が戻るまで待つ（戻る前に張り直すと device_missing になるため）
        if not _wait_until(lambda: _active_outputs_ready(db, backend), OUTPUT_WAIT_SECONDS):
            raise RoutingError("output_not_ready")
    if set_id in db.active_input_set_ids():
        db.set_input_active(None)
    return {"restarted": restarted}


# ---------- 再接続・起動時の復元 ----------
def relink_all(db, backend, registry: RouteRegistry, exclude=None, include_output=True) -> list:
    """再起動の後に、接続を張り直す。include_output=False のときは出力セットを触らない
    （出力セットを適用した直後に呼ぶと、仮想シンクを二重に作ってしまうため）。失敗はエラーコードの一覧で返す。"""
    problems = []
    active = db.active_set_id() if include_output else None
    if active is not None:
        try:
            activate_set(db, backend, registry, active, allow_restart=False)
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
                problems.append("chain_missing")
                continue
        try:
            _link_input(registry, backend, set_id, monitor, data["monitor_target"], int(data["latency_ms"]))
        except BackendError as e:
            problems.append(str(e))
    return problems


def restore_session(db, backend, registry: RouteRegistry) -> list:
    """起動時の復元。前回の接続を外し、使っていない入力の設定を消してから、有効なセットを張り直す。
    設定の削除は次の再起動で反映される（起動時は再起動を伴う変更を行わない）。"""
    problems = []
    try:
        backend.cleanup_session()
        active_inputs = set(db.active_input_set_ids())
        for name in backend.list_confs():
            if name.startswith(INPUT_PREFIX) and name[len(INPUT_PREFIX):].isdigit():
                if int(name[len(INPUT_PREFIX):]) not in active_inputs:
                    backend.write_conf(name, None)
    except BackendError as e:
        problems.append(str(e))
    problems += relink_all(db, backend, registry)
    return problems
