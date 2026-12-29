"""Simulated devices. These do not show that the logger works with real sensors."""

import json

from sensor_probe import ant_pages, compare, rides
from sensor_probe.devices import LIVE_EVERY, SAVE_EVERY, DeviceList
from test_rides import METER, WALL, Simulation, summaries

LIGHT, LIGHT_KIND, UNKNOWN_KIND = 3000, 35, 99


def content(path):
    return {item["device"]: item for item in json.loads(path.read_text())["devices"]}


def test_every_device_is_in_the_list_without_a_ride(tmp_path):
    devices = DeviceList(tmp_path / "rides", tmp_path / "run" / "live.json")
    devices.message(10, LIGHT, LIGHT_KIND, [80, 255, 255, 1, 81, 0, 1, 0])
    devices.message(10, 4000, UNKNOWN_KIND, [1, 0, 0, 0, 0, 0, 0, 0])
    devices.message(12, METER, ant_pages.POWER, [16, 1, 255, 90, 0, 0, 200, 0])
    devices.tick(12, WALL + 12)
    live = content(tmp_path / "run" / "live.json")
    assert live[LIGHT]["type"] == "bike light" and live[LIGHT]["made_by"] == "Bontrager"
    assert live[4000]["type"] == "type 99"
    assert live[METER]["latest"] == {"power": 200, "cadence": 90}
    assert live[LIGHT]["last_seen"] == WALL + 10


def test_history_continues_after_a_restart(tmp_path):
    first = DeviceList(tmp_path)
    first.message(0, LIGHT, LIGHT_KIND, [1] * 8)
    first.close(5, WALL)
    assert not (tmp_path / "live.json").exists()
    second = DeviceList(tmp_path)
    second.message(3, LIGHT, LIGHT_KIND, [2] * 8)
    second.close(3, WALL + 1000)
    item = content(tmp_path / "devices.json")[LIGHT]
    assert (item["first_seen"], item["last_seen"]) == (WALL - 5, WALL + 1000)
    assert item["messages"] == 2 and item["pages"] == [1, 2]


def test_history_does_not_wear_out_the_card(tmp_path):
    devices, saves = DeviceList(tmp_path), []
    write = devices._write
    devices._write = lambda path, value: (saves.append(path), write(path, value))
    for now in range(SAVE_EVERY):
        devices.message(now, LIGHT, LIGHT_KIND, [1] * 8)
        devices.tick(now, WALL + now)
    assert saves.count(devices.path) == 1
    assert saves.count(devices.live) == SAVE_EVERY / LIVE_EVERY


def test_wrong_clock_at_the_start_is_corrected(tmp_path):
    devices = DeviceList(tmp_path)
    devices.message(0, LIGHT, LIGHT_KIND, [1] * 8)
    devices.tick(0, 0)
    devices.close(60, WALL)
    assert content(tmp_path / "devices.json")[LIGHT]["first_seen"] == WALL - 60


def test_a_full_card_does_not_stop_the_logger(tmp_path, capsys):
    (tmp_path / "file").write_text("")
    devices = DeviceList(tmp_path, tmp_path / "file" / "live.json")
    devices.tick(0, WALL)
    assert "Cannot write" in capsys.readouterr().out


def test_a_ride_records_every_device(tmp_path):
    ride = Simulation(tmp_path)
    ride.run(5, 200)
    ride.send(LIGHT, LIGHT_KIND, [80, 255, 255, 1, 81, 0, 1, 0])
    ride.send(4000, UNKNOWN_KIND, [1] * 8)
    ride.run(60, 200)
    ride.logger.finish()
    (summary,) = summaries(tmp_path)
    assert {item["type"] for item in summary["sensors"]} == {"power", "heart rate", "bike light", "type 99"}
    assert "Bontrager (bike light)" in rides.table(tmp_path)
    assert list(compare.load(compare.newest(tmp_path))) == [METER]


def test_a_device_without_page_numbers_is_not_decoded():
    data = [80, 0, 0, 0, 9, 0, 0, 0]
    assert ant_pages.decode(ant_pages.SPEED_CADENCE, data) == {}
    assert ant_pages.page_number(ant_pages.SPEED_CADENCE, data) == 0


def test_speed_sensor_battery():
    fields = ant_pages.decode(ant_pages.SPEED, [0x84, 255, 128, 0x22, 0, 0, 0, 0])
    assert fields["battery"]["volts"] == 2.5 and fields["battery"]["status"] == "good"
