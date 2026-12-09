"""UI 文言（英語・日本語）。キーが無い場合はキー自体を返す。"""

_PAIRS = {
    "tab_output": ("Output", "出力"),
    "tab_sets": ("Sets", "セット"),
    "tab_eq": ("EQ", "EQ"),
    "tab_settings": ("Settings", "設定"),
    "refresh": ("Refresh", "再読み込み"),
    "volume": ("Volume", "音量"),
    "mute": ("Mute", "ミュート"),
    "set_default": ("Set as default", "既定にする"),
    "is_default": ("Default", "既定の出力"),
    "alias": ("Custom name", "カスタム名"),
    "save": ("Save", "保存"),
    "delete": ("Delete", "削除"),
    "create": ("Create", "作成"),
    "apply": ("Apply", "適用"),
    "none": ("(none)", "（なし）"),
    "saved": ("Saved.", "保存しました。"),
    "done": ("Done.", "完了しました。"),
    "conn_wired": ("Wired", "有線"),
    "conn_bluetooth": ("Bluetooth", "Bluetooth"),
    "conn_virtual": ("Virtual", "仮想"),
    "conn_unknown": ("Unknown", "不明"),
    "no_devices": ("No output devices found.", "出力デバイスが見つかりません。"),
    "set_name": ("New set name", "新しいセット名"),
    "master": ("Master volume", "マスター音量"),
    "delay": ("Delay", "遅延補正"),
    "eq_preset": ("Preset", "プリセット"),
    "eq_save_as": ("Save as preset", "プリセットとして保存"),
    "eq_delete": ("Delete preset", "プリセットを削除"),
    "eq_builtin_delete": ("Built-in presets cannot be deleted.", "標準プリセットは削除できません。"),
    "eq_preamp": ("Preamp", "プリアンプ"),
    "eq_note": ("On Linux (PipeWire), EQ is written to a filter-chain config.",
                "Linux（PipeWire）では EQ を filter-chain の設定ファイルに書き出します。"),
    "eq_applied": ("EQ written to {path}. Restart PipeWire to apply it.",
                   "EQ を {path} に書き出しました。PipeWire を再起動すると反映されます。"),
    "eq_unsupported": ("EQ is not supported on this platform yet.", "このOSではEQは未対応です。"),
    "language": ("Language", "言語"),
    "close_to_tray": ("Keep running in the tray when closed", "閉じるとトレイに常駐する"),
    "export": ("Export backup", "バックアップを書き出す"),
    "import": ("Import backup", "バックアップを読み込む"),
    "check_update": ("Check for updates", "更新を確認"),
    "restart_required": ("Restart AudioHub to apply the language change.", "言語の変更はアプリの再起動後に反映されます。"),
    "update_available": ("Version {version} is available.\n{url}", "新しいバージョン {version} があります。\n{url}"),
    "update_latest": ("You are using the latest version.", "最新版を使用しています。"),
    "update_failed": ("Could not check for updates.", "更新を確認できませんでした。"),
    "active_set": ("Applied set: {name}", "セットを適用しました：{name}"),
    "confirm_delete_set": ("Delete this set?", "このセットを削除しますか？"),
    "backend": ("Audio backend", "オーディオバックエンド"),
    "show": ("Show", "表示"),
    "quit": ("Quit", "終了"),
    "err_bluetooth_limit": ("Only one Bluetooth device can be used per set.",
                            "Bluetooth は 1 セットにつき 1 台までです。"),
    "err_duplicate": ("The same device is listed twice.", "同じデバイスが重複しています。"),
    "err_empty": ("The set has no devices.", "セットにデバイスがありません。"),
    "err_not_found": ("Set not found.", "セットが見つかりません。"),
    "err_device_missing": ("A device in this set is not connected.", "セット内のデバイスが接続されていません。"),
    "err_name_empty": ("Please enter a name.", "名前を入力してください。"),
    "err_name_exists": ("That name is already used.", "その名前は既に使われています。"),
    "err_backup_version": ("This backup file is not supported.", "このバックアップ形式には対応していません。"),
    "err_band_count": ("Invalid number of EQ bands.", "EQ のバンド数が正しくありません。"),
    "err_freq": ("Frequency must be between 20 Hz and 20 kHz.", "周波数は 20Hz〜20kHz にしてください。"),
    "err_q": ("Q must be between 0.1 and 10.", "Q は 0.1〜10 にしてください。"),
    "err_gain": ("Gain must be between -24 and 24 dB.", "ゲインは -24〜24dB にしてください。"),
}

_lang = "ja"


def set_language(lang: str) -> None:
    global _lang
    _lang = "en" if lang == "en" else "ja"


def t(key: str, **kwargs) -> str:
    pair = _PAIRS.get(key)
    if pair is None:
        return key
    text = pair[1] if _lang == "ja" else pair[0]
    return text.format(**kwargs) if kwargs else text
