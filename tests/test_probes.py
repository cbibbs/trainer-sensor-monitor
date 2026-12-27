"""Run the probes against stand-ins for the radio, not against real sensors."""

import asyncio
import json
from types import SimpleNamespace

from sensor_probe import ant_pages, ant_probe, ble_probe
from sensor_probe import ble_values as values


class FakeChannel:
    id = 0

    def __init__(self, messages):
        self.messages = messages
        self._ant = SimpleNamespace(send_acknowledged_data=lambda *_: None)

    def __getattr__(self, name):
        if name.startswith(("set_", "open", "enable_", "wait_")):
            return lambda *_: None
        raise AttributeError(name)


class FakeNode:
    messages = []

    def set_network_key(self, *_):
        pass

    def new_channel(self, *_):
        self.channel = FakeChannel(self.messages)
        return self.channel

    def start(self):
        for message in self.messages:
            self.channel.on_broadcast_data(message)

    def stop(self):
        pass


def extended(data, number, kind):
    return data + [0x80, number & 0xFF, number >> 8, kind, 5]


def test_ant_scan_tells_two_power_sources_apart(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ant_probe, "Node", FakeNode)
    monkeypatch.setattr(FakeNode, "messages", [
        extended([80, 255, 255, 1, 29, 0, 1, 0], 1000, ant_pages.POWER),
        extended([80, 255, 255, 1, 9, 0, 1, 0], 2000, ant_pages.POWER),
    ])
    ant_probe.scan(0.2, tmp_path)
    out = capsys.readouterr().out
    assert "device number 1000\n  made by: Saxonar (power2max)" in out
    assert "device number 2000\n  made by: Saris" in out


def test_ant_read_writes_a_summary(monkeypatch, tmp_path):
    monkeypatch.setattr(ant_probe, "Node", FakeNode)
    monkeypatch.setattr(ant_probe.time, "sleep", lambda _: None)
    monkeypatch.setattr(FakeNode, "messages", [[82, 255, 255, 8, 7, 0, 0x80, 0xA2]])
    assert ant_probe.read(1000, ant_pages.POWER, 1, tmp_path)
    summary = json.loads(next(tmp_path.glob("*.summary.json")).read_text())
    assert summary["battery"]["status"] == "good"


def test_ble_read(monkeypatch, tmp_path):
    level = SimpleNamespace(uuid=values.BATTERY_LEVEL, description="Battery", properties=["read"])
    locked = SimpleNamespace(uuid="locked", description="Locked", properties=["read"])
    service = SimpleNamespace(uuid="s", description="S", characteristics=[locked, level])

    class Services(list):
        def get_characteristic(self, target):
            return target == values.HEART_RATE_MEASUREMENT

    class Client:
        services = Services([service])

        def __init__(self, _):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def read_gatt_char(self, item):
            if item is locked:
                raise ble_probe.BleakError("not permitted")
            return bytearray([80])

        async def start_notify(self, _, callback):
            callback(None, bytearray([0x10, 60, 0, 4]))

    async def find(*_, **__):
        return SimpleNamespace(name="H10")

    monkeypatch.setattr(ble_probe, "BleakClient", Client)
    monkeypatch.setattr(ble_probe.BleakScanner, "find_device_by_address", find)
    assert asyncio.run(ble_probe.read("AA:BB", 0, tmp_path))
    summary = json.loads(next(tmp_path.glob("*.summary.json")).read_text())
    assert summary["battery"] == {"percent": 80}
    assert "rr_ms" in summary["seen"]
