# Project notes

- Read `docs/plan.md` first. Update it when the probe answers a question.
- Tests use simulated data. Never say that something works with a real sensor until the user has run it on the Pi.
- This repository is public. Never commit `recordings/`, serial numbers, Bluetooth addresses or heart data.
- Keep decoding (`ant_pages.py`, `ble_values.py`) free of hardware access, so that it stays testable.
- Run `pytest` before each commit.
