"""Read Bluetooth sensors with the computer's own Bluetooth radio."""

import asyncio

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from . import ble_values as values
from .recording import Recording, battery_text


async def scan(seconds):
    """List Bluetooth sensors. This connects to nothing."""
    print(f"Listening for {seconds} s. Wear the strap and turn the cranks.")
    found = await BleakScanner.discover(timeout=seconds, return_adv=True)
    count = 0
    for address, (device, advert) in found.items():
        name = advert.local_name or device.name or "no name"
        kinds = [text for service, text in ((values.HEART_RATE_SERVICE, "heart rate"),
                                            (values.POWER_SERVICE, "power"))
                 if service in advert.service_uuids]
        if kinds or "polar" in name.lower() or "power2max" in name.lower():
            count += 1
            print(f"{address}  {name}  ({', '.join(kinds) or 'type not advertised'})  "
                  f"signal {advert.rssi} dBm")
    if not count:
        print("No heart rate or power sensors found.")


async def read(address, seconds, folder, pair=False):
    """Connect to one sensor, read all it offers, then record live values."""
    device = await BleakScanner.find_device_by_address(address, timeout=20)
    if device is None:
        print("Not found in 20 s. Is it awake? Is the address from ble-scan?")
        return False
    seen, battery = set(), None
    with Recording(folder, f"ble-{address.replace(':', '')}") as recording:
        async with BleakClient(device) as client:
            if pair:
                await client.pair()
            identity = {}
            for service in client.services:
                print(f"\n{service.description}  {service.uuid}")
                if service.uuid == values.POLAR_STREAM_SERVICE:
                    seen.add("Polar ECG/accelerometer service")
                for item in service.characteristics:
                    print(f"  {item.description}  {item.uuid}  {','.join(item.properties)}")
                    if "read" not in item.properties:
                        continue
                    try:
                        data = bytes(await client.read_gatt_char(item))
                    except (BleakError, asyncio.TimeoutError) as error:
                        print(f"    could not read: {error}")
                        recording.add(uuid=item.uuid, error=str(error))
                        continue
                    recording.add(uuid=item.uuid, data=data.hex())
                    if item.uuid == values.BATTERY_LEVEL and data:
                        battery = {"percent": data[0]}
                        print(f"    battery {data[0]}%")
                    elif item.uuid in (values.MODEL, values.FIRMWARE, values.MANUFACTURER):
                        identity[item.uuid] = data.decode(errors="replace").strip("\0 ")
                        print(f"    {identity[item.uuid]}")
                    elif item.uuid == values.POWER_FEATURE:
                        names = values.power_features(data)
                        seen.update(f"supports {name}" for name in names)
                        print(f"    supports: {', '.join(names) or 'power only'}")

            def live(decoder, target):
                def on_data(_, data):
                    fields = decoder(bytes(data))
                    recording.add(uuid=target, data=bytes(data).hex(), **fields)
                    seen.update(fields)
                return on_data

            for target, decoder in ((values.HEART_RATE_MEASUREMENT, values.heart_rate),
                                    (values.POWER_MEASUREMENT, values.power)):
                if client.services.get_characteristic(target):
                    await client.start_notify(target, live(decoder, target))
            print(f"\nRecording live values for {seconds} s.")
            await asyncio.sleep(seconds)
        name = identity.get(values.MODEL) or device.name or address
        print(f"battery: {battery_text(battery)}")
        recording.summary(device=name, protocol="Bluetooth", battery=battery,
                          firmware=identity.get(values.FIRMWARE), seen=sorted(seen))
    return True
