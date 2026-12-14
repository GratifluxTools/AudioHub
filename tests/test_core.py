"""ロジック層のテスト（GUI を使わない）。実行: python -m pytest tests -q"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


@pytest.fixture()
def db(tmp_path):
    from db import Database
    database = Database(str(tmp_path / "test.db"))
    yield database
    database.close()


def member(device_id, volume=1.0, muted=False, delay=0):
    return {"device_id": device_id, "volume": volume, "is_muted": muted, "delay_ms": delay, "balance": 0}


# ---------- 設定 ----------
def test_config_roundtrip_and_unknown_keys(tmp_path):
    from config import Config
    path = str(tmp_path / "config.json")
    Config(language="en", close_to_tray=False).save(path)
    loaded = Config.load(path)
    assert loaded.language == "en" and loaded.close_to_tray is False

    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"language": "ja", "unknown": 1}, fh)
    assert Config.load(path).language == "ja"


def test_config_broken_file_falls_back_to_default(tmp_path):
    from config import Config
    path = tmp_path / "config.json"
    path.write_text("{ broken", encoding="utf-8")
    assert Config.load(str(path)) == Config()


# ---------- i18n ----------
def test_i18n_switch_and_fallback():
    from i18n import set_language, t
    set_language("en")
    assert t("tab_sets") == "Sets"
    set_language("ja")
    assert t("tab_sets") == "セット"
    assert t("no_such_key") == "no_such_key"


# ---------- DSP ----------
def test_make_bands_clamps_and_matches_freqs():
    from dsp_engine import BAND_FREQS, make_bands
    bands = make_bands([20] + [0] * 9)
    assert len(bands) == len(BAND_FREQS)
    assert bands[0]["gain"] == 12.0  # 上限でクランプ


def test_make_bands_wrong_count_raises():
    from dsp_engine import make_bands
    with pytest.raises(ValueError):
        make_bands([0, 0, 0])


def test_validate_bands_rejects_out_of_range():
    from dsp_engine import make_bands, validate_bands
    bands = make_bands([0] * 10)
    bands[0]["freq"] = 5
    with pytest.raises(ValueError, match="freq"):
        validate_bands(bands)


def test_auto_preamp_prevents_clipping():
    from dsp_engine import auto_preamp, make_bands
    assert auto_preamp(make_bands([6, 0, -3, 0, 0, 0, 0, 0, 0, 0])) == -6.0
    assert auto_preamp(make_bands([-2] * 10)) == 0.0


def test_output_eq_conf_is_stereo_and_contains_every_band():
    from dsp_engine import OUT_EQ_OUT, OUT_EQ_SINK, make_bands, output_eq_conf
    text = output_eq_conf(make_bands([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]), -10.0, "alsa_output.usb")
    assert text.count("bq_peaking") == 20            # 10 バンド × 2 チャンネル
    assert "audio.position = [ FL, FR ]" in text
    assert "audio.channels = 2" in text
    assert f'node.name = "{OUT_EQ_SINK}"' in text and f'node.name = "{OUT_EQ_OUT}"' in text
    assert 'target.object = "alsa_output.usb"' in text
    assert '"Gain" = 10.00' in text



# ---------- DB ----------
def test_builtin_presets_seeded(db):
    names = {p["name"] for p in db.list_eq_presets()}
    assert {"Flat", "Bass Boost", "Vocal", "Movie", "Gaming", "Late Night"} <= names


def test_builtin_preset_cannot_be_deleted(db):
    flat = next(p for p in db.list_eq_presets() if p["name"] == "Flat")
    assert db.delete_eq_preset(flat["preset_id"]) is False


def test_custom_preset_save_and_duplicate(db):
    from dsp_engine import make_bands
    pid = db.save_eq_preset("mine", make_bands([1] * 10))
    assert db.get_eq_preset(pid)["bands"][0]["gain"] == 1.0
    with pytest.raises(ValueError, match="name_exists"):
        db.save_eq_preset("mine", make_bands([0] * 10))
    assert db.delete_eq_preset(pid) is True


def test_set_crud_and_members(db):
    db.upsert_device("spk", "memory", "wired")
    db.upsert_device("bt", "memory", "bluetooth")
    sid = db.create_set("作業")
    db.save_set(sid, 0.8, None, [member("spk", 0.5, True, 12), member("bt")])
    data = db.get_set(sid)
    assert data["master_volume"] == pytest.approx(0.8)
    assert len(data["members"]) == 2
    assert data["members"][0]["is_muted"] == 1
    db.save_set(sid, 0.8, None, [member("spk")])
    assert len(db.get_set(sid)["members"]) == 1
    db.delete_set(sid)
    assert db.get_set(sid) is None


def test_create_set_rejects_empty_and_duplicate(db):
    with pytest.raises(ValueError, match="name_empty"):
        db.create_set("   ")
    db.create_set("A")
    with pytest.raises(ValueError, match="name_exists"):
        db.create_set("A")


def test_set_active_is_exclusive(db):
    a = db.create_set("A")
    b = db.create_set("B")
    db.set_active(a)
    db.set_active(b)
    assert db.active_set_id() == b


def test_backup_roundtrip_restores_sets_and_presets(tmp_path):
    from db import Database
    from dsp_engine import make_bands
    src = Database(str(tmp_path / "src.db"))
    src.upsert_device("spk", "memory", "wired")
    src.set_device_alias("spk", "リビング")
    pid = src.save_eq_preset("mine", make_bands([2] * 10))
    sid = src.create_set("映画")
    src.save_set(sid, 0.7, pid, [member("spk", 0.9)])
    backup = json.loads(json.dumps(src.export_backup()))
    src.close()

    dst = Database(str(tmp_path / "dst.db"))
    counts = dst.import_backup(backup)
    assert counts["sets"] == 1
    names = [s["name"] for s in dst.list_sets()]
    assert "映画" in names
    movie = next(s for s in dst.list_sets() if s["name"] == "映画")
    assert dst.get_set(movie["set_id"])["eq_preset_id"] is not None
    assert dst.device_aliases()["spk"] == "リビング"
    dst.close()


def test_backup_wrong_version_rejected(db):
    with pytest.raises(ValueError, match="backup_version"):
        db.import_backup({"backup_version": 999})


# ---------- ルーティング ----------
def test_bluetooth_limit_one_per_set():
    from routing import RoutingError, check_members
    conn = {"bt1": "bluetooth", "bt2": "bluetooth", "spk": "wired"}
    check_members([member("bt1"), member("spk")], conn)  # 1台はOK
    with pytest.raises(RoutingError, match="bluetooth_limit"):
        check_members([member("bt1"), member("bt2")], conn)


def test_wired_devices_have_no_limit():
    from routing import check_members
    conn = {f"w{i}": "wired" for i in range(6)}
    check_members([member(f"w{i}") for i in range(6)], conn)


def test_duplicate_member_rejected():
    from routing import RoutingError, check_members
    with pytest.raises(RoutingError, match="duplicate"):
        check_members([member("a"), member("a")], {})


def test_effective_volume_multiplies_and_clamps():
    from routing import effective_volume
    assert effective_volume(0.5, 0.5) == pytest.approx(0.25)
    assert effective_volume(2.0, 1.0) == 1.0


def test_delay_compensation_aligns_to_slowest():
    from routing import delay_compensation
    result = delay_compensation({"wired": 0, "bt": 180})
    assert result == {"wired": 180, "bt": 0}
    assert delay_compensation({}) == {}


# ---------- 更新確認 ----------
def test_parse_version_handles_prefix_and_missing_parts():
    from updater import parse_version
    assert parse_version("v1.2") == (1, 2, 0)
    assert parse_version("0.1.0") < parse_version("0.2.0")
