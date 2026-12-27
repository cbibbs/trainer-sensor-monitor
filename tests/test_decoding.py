from sensor_probe import ant_pages as ant
from sensor_probe import ble_values as ble
from sensor_probe.cli import parser
from sensor_probe.recording import Recording, report


def test_strap_battery_page_ignores_toggle_bit():
    for first in (0x07, 0x87):
        out = ant.decode(ant.HEART_RATE, [first, 85, 0xF0, 0x22, 0, 0, 0, 140])
        assert out["battery"] == {"percent": 85, "volts": 2.94, "status": "good"}
        assert out["heart_rate"] == 140


def test_strap_battery_page_with_no_values():
    out = ant.decode(ant.HEART_RATE, [7, 0xFF, 0xFF, 0x7F, 0, 0, 0, 60])
    assert out["battery"] == {"percent": None, "volts": None, "status": "not reported"}


def test_power_meter_battery_page():
    # 1800 units of 2 s is one hour; descriptor 0xC2 is 2 V, low, 2 s units.
    out = ant.decode(ant.POWER, [82, 0xFF, 0xFF, 0x08, 0x07, 0, 0x80, 0xC2])
    assert out["battery"] == {"percent": None, "volts": 2.5, "status": "low",
                              "operating_hours": 1.0}
    # The same count in 16 s units.
    out = ant.decode(ant.POWER, [82, 0xFF, 0xFF, 0x08, 0x07, 0, 0x80, 0x42])
    assert out["battery"]["operating_hours"] == 8.0


def test_manufacturers_tell_the_meter_from_the_trainer():
    assert "power2max" in ant.decode(ant.POWER, [80, 255, 255, 1, 29, 0, 1, 0])["manufacturer"]
    assert ant.decode(ant.POWER, [80, 255, 255, 1, 9, 0, 1, 0])["manufacturer"] == "Saris"


def test_power_page():
    assert ant.decode(ant.POWER, [16, 1, 255, 90, 0, 0, 0x2C, 1]) == {"power": 300, "cadence": 90}


def test_ble_heart_rate():
    out = ble.heart_rate(bytes([0x16, 60, 0x00, 0x04, 0x00, 0x02]))
    assert out == {"heart_rate": 60, "skin_contact": True, "rr_ms": [1000, 500]}


def test_ble_power():
    assert ble.power(bytes([0x20, 0, 0x2C, 1, 5, 0, 0, 0]))["power"] == 300
    assert ble.power_features(bytes([0x08, 0x02, 0, 0])) == [
        "crank revolutions", "zero-offset calibration"]


def test_report(tmp_path):
    assert "No results" in report(tmp_path)
    with Recording(tmp_path, "x") as recording:
        recording.add(data="00")
        recording.summary(device="H10", protocol="Bluetooth", battery={"percent": 80},
                          seen=["rr_ms"])
    assert "| H10 | Bluetooth | 80% | rr_ms |" in report(tmp_path)


def test_commands_parse():
    args = parser().parse_args(["ant-read", "power", "1234"])
    assert (args.kind, args.number, args.seconds) == ("power", 1234, 120)
