"""Listen to ANT+ sensors through a USB stick."""

import threading
import time
from contextlib import contextmanager

from openant.devices import ANTPLUS_NETWORK_KEY
from openant.easy.channel import Channel
from openant.easy.exception import AntException
from openant.easy.node import Node
from usb.core import USBError

from . import ant_pages as pages
from .recording import Recording, battery_text

ANTPLUS_FREQUENCY = 57
START_TRIES = 3
PERIODS = {pages.HEART_RATE: 8070, pages.POWER: 8182}
# The pages worth asking for, on top of what the sensor sends by itself.
REQUESTS = {pages.HEART_RATE: (7, 1, 2, 3), pages.POWER: (82, 80, 81)}


def _close(node):
    """Reset the stick, so that it does not keep receiving with nobody listening."""
    try:
        node.ant.reset_system()
    except USBError:
        pass  # The stick is gone or stuck. The next start resets it again.
    finally:
        node.stop()


def _start_node():
    """Start the stick. Sometimes it does not answer; starting again also resets its USB side."""
    for tries_left in reversed(range(START_TRIES)):
        node = Node()
        try:
            node.set_network_key(0, ANTPLUS_NETWORK_KEY)
            return node
        except AntException:
            _close(node)
            if not tries_left:
                raise
            print("The ANT+ stick did not answer. Trying again...")
        except BaseException:
            _close(node)
            raise


@contextmanager
def open_node():
    node = _start_node()
    try:
        yield node
    finally:
        _close(node)


def _listen(node):
    """Deliver messages in the background, so this thread can send requests."""
    threading.Thread(target=node.start, daemon=True).start()


def _merge(seen, fields):
    seen.update({key: value for key, value in fields.items() if value is not None})


def open_scan(node, on_data):
    """Receive from every ANT+ sensor in range. This only listens; it sends nothing."""
    channel = node.new_channel(Channel.Type.UNIDIRECTIONAL_RECEIVE_ONLY, 0, 0)
    channel.on_broadcast_data = on_data
    channel.on_acknowledge_data = on_data
    channel.set_id(0, 0, 0)
    channel.set_period(0)
    channel.set_rf_freq(ANTPLUS_FREQUENCY)
    channel.enable_extended_messages(1)
    channel.open_rx_scan_mode()
    _listen(node)


def scan(seconds, folder):
    """List every ANT+ sensor in range. This only listens; it sends nothing."""
    devices = {}
    with Recording(folder, "ant-scan") as recording, open_node() as node:
        def on_data(data):
            if len(data) < 13:
                return
            number, kind = data[9] | data[10] << 8, data[11]
            recording.add(device=number, type=kind, data=bytes(data[:8]).hex())
            device = devices.setdefault((kind, number), {"pages": set()})
            device["pages"].add(pages.page_number(kind, data))
            _merge(device, pages.decode(kind, data))

        open_scan(node, on_data)
        print(f"Listening for {seconds} s. Wear the strap and turn the cranks.")
        time.sleep(seconds)
    if not devices:
        print("No ANT+ sensors found.")
    for (kind, number), device in sorted(devices.items()):
        name = pages.DEVICE_TYPES.get(kind, f"type {kind}")
        print(f"\n{name}, device number {number}")
        print(f"  made by: {device.get('manufacturer', 'not received')}")
        print(f"  battery: {battery_text(device.get('battery'))}")
        print(f"  pages:   {sorted(device['pages'])}")


def _request(channel, page):
    """Ask for one page. openant's own helper retries for ever, so send it here."""
    try:
        channel._ant.send_acknowledged_data(channel.id, pages.request_page(page))
        channel.wait_for_event([5])  # EVENT_TRANSFER_TX_COMPLETED
        return True
    except AntException:
        return False


def read(number, kind, seconds, folder):
    """Follow one sensor and ask it for its battery and product pages."""
    label = pages.DEVICE_TYPES[kind]
    seen, page_set = {}, set()
    with Recording(folder, f"ant-{number}") as recording, open_node() as node:
        channel = node.new_channel(Channel.Type.BIDIRECTIONAL_RECEIVE)
        first = threading.Event()

        def on_data(data):
            recording.add(device=number, type=kind, data=bytes(data[:8]).hex())
            page_set.add(pages.page_number(kind, data))
            _merge(seen, pages.decode(kind, data))
            first.set()

        channel.on_broadcast_data = on_data
        channel.on_acknowledge_data = on_data
        channel.set_period(PERIODS[kind])
        channel.set_search_timeout(255)  # never stop searching
        channel.set_rf_freq(ANTPLUS_FREQUENCY)
        channel.set_id(number, kind, 0)
        channel.open()
        _listen(node)
        print(f"Waiting for {label} device {number}...")
        if not first.wait(30):
            print("Not found in 30 s. Is it awake? Is the number from ant-scan?")
            return False
        end = time.monotonic() + seconds
        for page in REQUESTS[kind]:
            accepted = _request(channel, page)
            print(f"  asked for page {page}: {'accepted' if accepted else 'no answer'}")
            time.sleep(2)
        time.sleep(max(0, end - time.monotonic()))
        print(f"\npages received: {sorted(page_set)}")
        print(f"battery:        {battery_text(seen.get('battery'))}")
        recording.summary(
            device=f"{seen.get('manufacturer', label)} {number}", protocol="ANT+",
            battery=seen.get("battery"), pages=sorted(page_set),
            seen=sorted(key for key in seen if key != "battery"),
        )
    return True
