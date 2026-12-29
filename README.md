# trainer-sensor-monitor

A Raspberry Pi next to a bike trainer listens to the sensors that Zwift does not use.
The first goal is to find out how much battery information those sensors really send.

**Status:** `ant-scan` and `ant-read` have run on the Pi with a real power meter and heart rate strap.
Both sensors send more than "low" over ANT+. The Bluetooth commands have not run with real sensors.
See [docs/plan.md](docs/plan.md) for the plan and the reasons.

## Install on the Pi

You need Python 3.10 or later and an ANT+ USB stick.

The Raspberry Pi Model B+ (2014) has no Wi-Fi and no Bluetooth. Use a 32-bit Raspberry Pi OS Lite and an
Ethernet cable. ANT+ needs only the USB stick. For Bluetooth, see the next section.

```bash
sudo apt install -y git python3-venv libusb-1.0-0
git clone https://github.com/cbibbs/trainer-sensor-monitor.git
cd trainer-sensor-monitor
python3 -m venv .venv
.venv/bin/pip install -e .
echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="0fcf", MODE="0666"' | sudo tee /etc/udev/rules.d/42-ant-usb-sticks.rules
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=usb --attr-match=idVendor=0fcf --action=add
```

The last three commands install a udev rule, which lets your user open the USB stick.
Unplug the USB stick and plug it in again after the last command.

### Bluetooth (optional)

Use a USB Bluetooth adapter (version 4.0 or later, supported by Linux) on the Pi, or use a laptop with Bluetooth
near the trainer. On that computer, clone the repository, make the `.venv`, and then run:

```bash
.venv/bin/pip install -e '.[ble]'
```

On Windows, use `.venv\Scripts\` in place of `.venv/bin/`.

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

## Record rides

The ride logger listens all the time, but writes only during a ride. A ride starts after you pedal for 10 seconds, and
ends 5 minutes after the last pedal stroke. The logger only listens, so it does not disturb Zwift.

```bash
.venv/bin/sensor-probe ride-log
```

Stop it with Ctrl+C. List the rides with their average power, heart rate and battery data:

```bash
.venv/bin/sensor-probe ride-list
```

Compare the two power meters in the newest ride, second by second:

```bash
.venv/bin/sensor-probe ride-compare
```

For each ride, `recordings/` gets a `-ride.jsonl` file with all the raw messages and a `-ride.json` file with the summary.

To start the logger with the Pi (this expects the repository in your home folder):

```bash
sudo cp deploy/ride-log@.service /etc/systemd/system/
sudo systemctl enable --now ride-log@$USER
```

See what it does with `journalctl -u ride-log@$USER -f`. Only one program can use the ANT+ stick, so stop the logger
before you use `ant-scan` or `ant-read`:

```bash
sudo systemctl stop ride-log@$USER
```

## Web page

The web page shows two things:

- **Devices:** every ANT+ device that the logger sees now or saw before, also bike lights or sensors of a neighbour.
- **Rides:** each ride with charts of power, heart rate and cadence, and the devices in it. For the
  power meters, you can change the smoothing, zoom to a part, and see the difference.

The Pi only sends files, and your browser does the calculations. To start the page with the Pi:

```bash
sudo cp deploy/ride-log@.service deploy/ride-web@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable ride-log@$USER ride-web@$USER
sudo systemctl restart ride-log@$USER ride-web@$USER
```

Then open `http://NAME.local:8080/`, where `NAME` is the output of `hostname` on the Pi. If that does not work, use the
first address from `hostname -I`. The page has no password, so everybody in your home network can open it. Do not make
it available from the internet.

The logger keeps the list of devices in `recordings/devices.json`. It keeps raw messages only during a ride.

## Privacy

`recordings/` holds heart data and serial numbers. Git ignores it. This repository is public, so do not add those files.

## Development

```bash
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```
