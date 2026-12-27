"""Decode the 8-byte ANT+ pages the probe needs. No hardware access here.

The layouts come from openant's source, public forum posts and general
knowledge. They have not been checked against the official ANT+ documents,
so every recording also keeps the raw bytes.
"""

HEART_RATE = 120
POWER = 11
DEVICE_TYPES = {HEART_RATE: "heart rate", POWER: "power", 17: "trainer (FE-C)",
                121: "speed+cadence", 122: "cadence", 123: "speed"}
MANUFACTURERS = {1: "Garmin", 9: "Saris", 29: "Saxonar (power2max)", 32: "Wahoo",
                 123: "Polar"}
BATTERY_STATUS = {1: "new", 2: "good", 3: "ok", 4: "low", 5: "critical"}


def manufacturer_name(number):
    return MANUFACTURERS.get(number, f"manufacturer {number}")


def page_number(device_type, data):
    """Heart rate straps flip the top bit of byte 0; it is not part of the page number."""
    return data[0] & 0x7F if device_type == HEART_RATE else data[0]


def _voltage_and_status(fraction, descriptor):
    coarse = descriptor & 0x0F
    code = (descriptor >> 4) & 0x07
    return {
        # Coarse value 15 means "no voltage reported".
        "volts": None if coarse == 0x0F else round(coarse + fraction / 256, 2),
        "status": BATTERY_STATUS.get(code, "not reported"),
    }


def decode(device_type, data):
    """Return the useful fields of one page, or {} if the page is not decoded."""
    page = page_number(device_type, data)
    out = {}
    if device_type == HEART_RATE:
        out["heart_rate"] = data[7]
        if page == 1:
            out["operating_hours"] = round(int.from_bytes(data[1:4], "little") * 2 / 3600, 1)
        elif page == 2:
            out["manufacturer"] = manufacturer_name(data[1])
        elif page == 7:
            percent = data[1] if data[1] <= 100 else None
            out["battery"] = {"percent": percent, **_voltage_and_status(data[2], data[3])}
        return out
    if page == 80:
        out["manufacturer"] = manufacturer_name(int.from_bytes(data[4:6], "little"))
        out["model"] = int.from_bytes(data[6:8], "little")
    elif page == 82:
        seconds = int.from_bytes(data[3:6], "little") * (2 if data[7] & 0x80 else 16)
        out["battery"] = {"percent": None, **_voltage_and_status(data[6], data[7]),
                          "operating_hours": round(seconds / 3600, 1)}
    elif device_type == POWER and page == 16:
        out["power"] = int.from_bytes(data[6:8], "little")
        out["cadence"] = None if data[3] == 0xFF else data[3]
    return out


def request_page(page, times=4):
    """Build common page 70, which asks a sensor to send one page."""
    return [70, 0xFF, 0xFF, 0xFF, 0xFF, times, page, 1]
