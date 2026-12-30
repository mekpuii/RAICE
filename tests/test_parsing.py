from app.config import DEFAULTS
from app.hw.parsing import normalize_fields, parse_mqtt, parse_serial_line

FM = DEFAULTS["field_map"]
MQ = DEFAULTS["mqtt"]


def test_normalize_aliases_and_types():
    f = normalize_fields({"ratio": "4.2", "Impacts": 12, "band": [0.1, 0.2, 0.3, 0.4], "fault": 0,
                          "fw_state": "run", "junk": 1}, FM)
    assert f["rms_ratio"] == 4.2 and f["impact_rate"] == 12.0
    assert f["band"] == [0.1, 0.2, 0.3, 0.4]
    assert f["fault"] is False and f["fw_state"] == "RUN"
    assert "junk" not in f


def test_normalize_rejects_nan_and_bad_band():
    f = normalize_fields({"rms_ratio": float("nan"), "band": [1, "x"]}, FM)
    assert f == {}


def test_parse_mqtt_feat_topic():
    r = parse_mqtt("raice/mill/vta12-1a/feat", b'{"rms_ratio": 1.2, "impact_rate": 3}', MQ, FM)
    assert r["machine"] == "vta12-1a" and r["kind"] == "feat" and r["fields"]["rms_ratio"] == 1.2


def test_parse_mqtt_event_and_ignored():
    r = parse_mqtt("raice/mill/m1/event", b'{"type": "ALARM_ON"}', MQ, FM)
    assert r["kind"] == "event" and r["event"]["type"] == "ALARM_ON"
    assert parse_mqtt("raice/mill/m1/feat", b"not json", MQ, FM) is None
    assert parse_mqtt("other/topic", b'{"x": 1}', MQ, FM) is None      # no machine anywhere


def test_parse_mqtt_default_machine_for_legacy_topic():
    mq = {**MQ, "default_machine": "vta12-1a"}
    r = parse_mqtt("legacy/sensor", b'{"ratio": 2.0}', mq, FM)
    assert r and r["machine"] == "vta12-1a" and r["fields"]["rms_ratio"] == 2.0


def test_serial_json_and_csv():
    a = parse_serial_line('{"machine":"m2","rms_ratio":3.3}', "m1", FM)
    assert a == {"machine": "m2", "fields": {"rms_ratio": 3.3}}
    b = parse_serial_line("m3,1.5,10,0.4", "m1", FM)
    assert b["machine"] == "m3" and b["fields"]["rms_ratio"] == 1.5 and b["fields"]["persist"] == 0.4
    c = parse_serial_line("1.5,10", "m1", FM)
    assert c["machine"] == "m1" and c["fields"]["impact_rate"] == 10.0
    assert parse_serial_line("", "m1", FM) is None
    assert parse_serial_line("boot: ESP32 ready", "m1", FM) is None


def test_temperature_aliases_and_csv():
    from app.config import DEFAULTS
    from app.hw.parsing import normalize_fields, parse_serial_line
    fm = DEFAULTS["field_map"]
    assert normalize_fields({"temperature": "41.5"}, fm)["temp_c"] == 41.5
    r = parse_serial_line("vta12-1a,1.1,2,0.2,3.2,3.0,6.5,40.2", "x", fm)
    assert r["fields"]["temp_c"] == 40.2
