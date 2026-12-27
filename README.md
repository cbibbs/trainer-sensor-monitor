# trainer-sensor-monitor

A Raspberry Pi next to a bike trainer listens to the sensors that Zwift does not use.
The first goal is to find out how much battery information those sensors really send.

**Status:** the probe is written, and its tests use simulated data. It has not run with real sensors yet.
See [docs/plan.md](docs/plan.md) for the plan and the reasons.

## Install on the Pi

You need Python 3.10 or later, an ANT+ USB stick, and Bluetooth.

```bash
sudo apt install -y git python3-venv libusb-1.0-0
git clone https://github.com/cbibbs/trainer-sensor-monitor.git
cd trainer-sensor-monitor
python3 -m venv .venv
.venv/bin/pip install -e .
sudo .venv/bin/python -m openant.udev_rules
```

Unplug the USB stick and plug it in again after the last command.

## Use

Wear the strap, and turn the cranks. The power meter goes to sleep about two minutes after you stop.

1. List the ANT+ sensors, and write down the device numbers:

   ```bash
   .venv/bin/sensor-probe ant-scan
   ```

   The Hammer trainer can also appear as a power sensor. Use the "made by" line to tell them apart:
   the NGeco should show "Saxonar (power2max)", and the Hammer should show "Saris".

2. Ask each sensor for its battery data (replace the numbers):

   ```bash
   .venv/bin/sensor-probe ant-read power 12345
   ```

   ```bash
   .venv/bin/sensor-probe ant-read hr 12345
   ```

3. List the Bluetooth sensors, then read each one (replace the address):

   ```bash
   .venv/bin/sensor-probe ble-scan
   ```

   ```bash
   .venv/bin/sensor-probe ble-read AA:BB:CC:DD:EE:FF
   ```

   Do not connect to the Hammer: that could take its connection away from Zwift.
   If the H10 refuses some reads, try again with `--pair` at the end.

4. Compare the results:

   ```bash
   .venv/bin/sensor-probe report
   ```

## Privacy

`recordings/` holds heart data and serial numbers. Git ignores it. This repository is public, so do not add those files.

## Development

```bash
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```
