"""Decode the standard Bluetooth values the probe needs. No hardware access here."""


def uuid(short):
    return f"0000{short:04x}-0000-1000-8000-00805f9b34fb"


HEART_RATE_SERVICE = uuid(0x180D)
POWER_SERVICE = uuid(0x1818)
BATTERY_LEVEL = uuid(0x2A19)
HEART_RATE_MEASUREMENT = uuid(0x2A37)
POWER_MEASUREMENT = uuid(0x2A63)
POWER_FEATURE = uuid(0x2A65)
MODEL = uuid(0x2A24)
FIRMWARE = uuid(0x2A26)
MANUFACTURER = uuid(0x2A29)
# Polar's own service for ECG and accelerometer data.
POLAR_STREAM_SERVICE = "fb005c80-02e7-f387-1cad-8acd2d8df0c8"

POWER_FEATURES = {0: "pedal balance", 1: "torque", 2: "wheel revolutions",
                  3: "crank revolutions", 9: "zero-offset calibration"}


def heart_rate(data):
    flags, position = data[0], 1
    size = 2 if flags & 1 else 1
    out = {"heart_rate": int.from_bytes(data[position:position + size], "little")}
    position += size
    if flags & 4:
        out["skin_contact"] = bool(flags & 2)
    if flags & 8:
        out["energy_kj"] = int.from_bytes(data[position:position + 2], "little")
        position += 2
    if flags & 16:
        # Beat intervals are in 1/1024 s.
        out["rr_ms"] = [round(int.from_bytes(data[i:i + 2], "little") * 1000 / 1024)
                        for i in range(position, len(data) - 1, 2)]
    return out


def power(data):
    flags = int.from_bytes(data[:2], "little")
    out = {"power": int.from_bytes(data[2:4], "little", signed=True)}
    if flags & 1:
        # The percentage is in steps of 0.5.
        out["pedal_balance"] = data[4] / 2
    if flags & 1 << 5:
        out["crank_revolutions"] = True
    return out


def power_features(data):
    bits = int.from_bytes(data[:4], "little")
    return [name for bit, name in POWER_FEATURES.items() if bits >> bit & 1]
