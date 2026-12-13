"""自動切替。デバイスの接続・切断を検出し、登録されたルールに従って出力・入力のセットを適用する。"""


def diff_devices(previous, current) -> list:
    """前回と今回の差分（(イベント, デバイスID) の一覧）。最初の読み取りでは発火させない。"""
    if previous is None:
        return []
    events = [("connect", d) for d in sorted(current - previous)]
    events += [("disconnect", d) for d in sorted(previous - current)]
    return events


class DeviceWatcher:
    def __init__(self):
        self.previous = None

    def update(self, device_ids) -> list:
        current = set(device_ids)
        events = diff_devices(self.previous, current)
        self.previous = current
        return events


def rules_for_events(rules: list, events: list) -> list:
    matched = []
    for event, device_id in events:
        for rule in rules:
            if rule["enabled"] and rule["trigger_device_id"] == device_id and rule["event_type"] == event:
                matched.append(rule)
    return matched
