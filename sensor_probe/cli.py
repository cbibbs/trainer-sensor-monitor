"""Command line for the probe."""

import argparse
import asyncio
import sys


def parser():
    top = argparse.ArgumentParser(prog="sensor-probe", description=__doc__)
    top.add_argument("--folder", default="recordings", help="where recordings go")
    commands = top.add_subparsers(dest="command", required=True)

    def add(name, text, seconds=None):
        command = commands.add_parser(name, help=text, description=text)
        if seconds:
            command.add_argument("--seconds", type=int, default=seconds)
        return command

    add("ant-scan", "List ANT+ sensors in range.", 60)
    ant = add("ant-read", "Ask one ANT+ sensor for its battery data.", 120)
    ant.add_argument("kind", choices=("hr", "power"))
    ant.add_argument("number", type=int, help="device number from ant-scan")
    add("ble-scan", "List Bluetooth sensors in range.", 20)
    ble = add("ble-read", "Read everything one Bluetooth sensor offers.", 30)
    ble.add_argument("address", help="address from ble-scan")
    ble.add_argument("--pair", action="store_true", help="pair before reading")
    add("report", "Compare the results so far.")
    live = "file with the devices that the logger sees now (default: live.json in the folder)"
    add("ride-log", "Record rides. Each ride starts and stops by itself.").add_argument("--live", help=live)
    web = add("web", "Show the devices and the rides on a web page in the home network.")
    web.add_argument("--port", type=int, default=8080)
    web.add_argument("--live", help=live)
    add("ride-list", "List the recorded rides.")
    ride = add("ride-compare", "Compare the two power meters in one ride.")
    ride.add_argument("file", nargs="?", help="a -ride.jsonl file (default: the newest ride)")
    return top


def run(args):
    if args.command == "report":
        from .recording import report
        print(report(args.folder))
        return True
    if args.command == "ride-log":
        from . import rides
        rides.log(args.folder, args.live)
        return True
    if args.command == "web":
        from . import web
        web.serve(args.folder, args.live, args.port)
        return True
    if args.command == "ride-list":
        from . import rides
        print(rides.table(args.folder))
        return True
    if args.command == "ride-compare":
        from . import compare
        path = args.file or compare.newest(args.folder)
        print(compare.compare(path) if path else f"No rides in {args.folder}.")
        return True
    if args.command.startswith("ant"):
        from . import ant_pages, ant_probe
        if args.command == "ant-scan":
            ant_probe.scan(args.seconds, args.folder)
            return True
        kind = ant_pages.HEART_RATE if args.kind == "hr" else ant_pages.POWER
        return ant_probe.read(args.number, kind, args.seconds, args.folder)
    try:
        from . import ble_probe
    except ModuleNotFoundError as error:
        if error.name != "bleak":
            raise
        sys.exit("Bluetooth support is not installed. Run: pip install -e '.[ble]'")
    if args.command == "ble-scan":
        asyncio.run(ble_probe.scan(args.seconds))
        return True
    return asyncio.run(ble_probe.read(args.address, args.seconds, args.folder, args.pair))


def main():
    args = parser().parse_args()
    try:
        ok = run(args)
    except KeyboardInterrupt:
        sys.exit("Stopped.")
    except Exception as error:
        if type(error).__name__ == "DriverNotFound":
            sys.exit("No ANT+ USB stick found. Plug it in, and check it with lsusb.")
        if type(error).__name__ == "AntException":
            sys.exit(f"The ANT+ stick stopped answering: {error}. "
                     "Unplug it, plug it in again, and repeat the command.")
        if args.command.startswith("ble") and (
                isinstance(error, FileNotFoundError) or "Bleak" in type(error).__name__):
            sys.exit(f"Bluetooth failed: {error or type(error).__name__}. "
                     "Check it with: bluetoothctl show")
        if getattr(error, "errno", None) == 16:
            sys.exit("Another program uses the ANT+ stick. If it is the ride logger, stop it with: "
                     "sudo systemctl stop ride-log@$USER")
        if getattr(error, "errno", None) == 13:
            sys.exit("No permission to use the USB stick. Install the udev rule (see README).")
        raise
    sys.exit(0 if ok else 1)
