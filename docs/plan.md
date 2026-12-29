# Plan

## Hardware

| Part | Role |
|---|---|
| Raspberry Pi Model B+ V1.2 (2014) | Runs this software. One slow core, 512 MB, no Wi-Fi, no Bluetooth |
| ANT+ USB stick | Receives ANT+ |
| power2max NGeco | Power meter on the crank. Zwift does not use it. |
| Polar H10 | Heart rate strap |
| Hammer trainer | Gives Zwift its power data |

## Questions for the probe

Battery data over ANT+ **or** Bluetooth is enough for each sensor. ANT+ comes first, and Bluetooth is only a fallback.

1. Does the NGeco send battery page 82 over ANT+, by itself or on request? Which fields are filled in?
2. Does the NGeco have the Bluetooth battery service? (Only if question 1 gives no useful data.)
3. Does the H10 send battery page 7 over ANT+?
4. Does the H10 give its battery percentage over Bluetooth without pairing? (Only if question 3 gives no useful data.)

## Answers

From the first real runs on the Pi (`ant-scan` and `ant-read`, 2026-12-28):

| Question | Answer |
|---|---|
| 1. NGeco, page 82 | **Yes.** The NGeco sends page 82, and `ant-scan` receives it without a request. It fills in the voltage, the status and the hours of use. That is more than "low". It also accepts the request from `ant-read`. |
| 2. NGeco, Bluetooth | Not necessary, because ANT+ gives the data. |
| 3. H10, page 7 | **Yes.** The H10 sends page 7 by itself, with a percentage and a status, but no voltage. It did not answer the request for its operating time (page 1). All values on this evening were 100%, status "ok". |
| 4. H10, Bluetooth | Not necessary, because ANT+ gives the data. |

Both sensors send more than "low" over ANT+, so the project does not need Bluetooth for battery data.

The "made by" line separates the two power meters: the NGeco shows "Saxonar (power2max)", and the Hammer shows "Saris".
The Hammer sent no battery page in a 120 s scan.

The NGeco's voltage and status are not steady. In three runs on the same evening, the voltage was 2.79 V, 2.95 V and
2.94 V, and the status went from "good" to "new", while the hours went up by 0.1. The cause is not known. One reading is
not enough to judge the battery, so step 4 must use many readings.

The ANT+ stick did not answer one time, when `ant-read` started soon after a scan. The cause is not proven. The probe
now resets the stick when it stops, and tries again when it starts. With this
change, five scans and one read in sequence started without a problem on the Pi. The stick did not fail in that test, so
the second try has run only with a simulated stick. The ride logger must also recover without help.

We do not know how exact the H10 percentage is, or how it relates to the status. Only later readings can show this.

## What we know

| Fact | Source |
|---|---|
| The H10 allows two Bluetooth connections. This is on by default. | Polar H10 manual |
| The H10 has a "Secure mode", on by default. Protected data needs pairing. | Polar H10 manual |
| The H10 gives beat intervals, ECG (130 Hz) and accelerometer data (25 to 200 Hz). | Polar BLE SDK |
| The NGeco sends power and cadence. Torque, left/right balance and pedal smoothness are a paid upgrade. | power2max manual |
| The NGeco uses a CR2450 battery for about 400 hours. Its accuracy is ±2%. | power2max manual |
| `openant` decodes page 82, but not heart rate page 7. | openant 1.3.4 source |

The decoding of ANT+ pages 7 and 82 agrees with copies of the official documents: Common Data Pages Rev 3.1
(D00001198) and Heart Rate Rev 2.1 (D00000693). These can be old revisions, so recordings still keep the raw bytes.
The operating time should go back to zero when the battery is replaced. The NGeco has not been checked for this.

## Steps

1. **Probe** (done). It answered the questions above.
2. **Ride logger** (works on the Pi). It starts when pedalling starts, and saves one file for each
   ride and a summary with the battery data. The service started and ended
   a short ride by itself. The start after a restart of the Pi is not tested yet.
3. **Compare the NGeco with the Hammer** (works on the first real ride). `ride-compare` shows the difference, drift and
   missing data. In that ride, the Hammer read about 3% higher than the NGeco, with no missing data and no delay. A
   crank meter normally reads a little higher than a trainer, so one meter or both are not exact. The
   difference was almost the same number of watts in easy and hard blocks. One ride is not enough to say which meter is
   wrong. Next: a spindown calibration of the Hammer, then a second ride. The logger also records the Hammer, so the Zwift file is not necessary.
4. **Battery history and alerts.** The design depends on the probe results.
5. **Web page** (opened from the Pi; the newest functions are tested only with simulated data). It shows every ANT+ device
   that the logger sees, and the data of each ride. The ride page compares the power meters.
6. **ECG recording.** Optional. Needs Bluetooth.

Do not design steps 4 and 6 in detail before there are results from more real rides.

## Decisions

| Decision | Reason |
|---|---|
| Write our own ride logger | The page of [PowerLogger](https://codeberg.org/nielsveenman/PowerLogger) mentions no automatic start with pedalling and no sensor battery data. |
| Record raw messages of all ANT+ devices during a ride | We can decode them again, and step 3 needs the Hammer too. |
| Outside a ride, keep only a list of the devices, without raw messages | Raw messages all day would fill the SD card. |
| The browser decodes the rides and draws the charts; the Pi only sends files | The Pi is slow, and the logger must not lose messages. |
| The web service makes a compressed copy of each finished ride, once | The Wi-Fi at the trainer is weak: a ride of 2 MB took 40 s to reach the Mac, but 0.06 s inside the Pi. The copy is much smaller. |
| The web page is a separate service, and gets live data from a file in memory | Only one program can use the ANT+ stick. A problem in the page cannot stop the logger, and the SD card does not wear out. |
| Compare second by second, from the running total in ANT+ page 16 | The average of the received messages depends on lost messages, sleep and zeros, so it is not fair. |
| Compare by power only in 30-second blocks with an even effort | Sorting single seconds gave a false pattern, because the two meters do not follow short changes in the same way. |
| Probe first | We do not know what the sensors send. |
| Read the NGeco over ANT+ | Many receivers can listen at the same time. |
| Read the H10 over ANT+ for heart rate and battery; Bluetooth is optional | The H10 sends its battery percentage over ANT+. The Pi has no Bluetooth, so only ECG needs an adapter or another computer. |
| Scan before reading | The Hammer can look like a second power meter, so the user must select the device. |
| Python, `openant` and `bleak` | They cover ANT+ and Bluetooth on the Pi. |
