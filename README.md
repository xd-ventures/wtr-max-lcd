# wtrlcd

wtrlcd shows TrueNAS pool health, drive bay status and scrub progress on the front LCD of
an AOOSTAR WTR Max. It runs as a TrueNAS custom app and can also display messages from ntfy.

This early release has been tested on one WTR Max running TrueNAS 25.10.8.
[Installation and hardware-free preview](#running) · [Hardware test results](#what-is-tested)

![Sample LCD screen showing a healthy pool, drive bays and temperatures](docs/main-screen.png)

## Screens

| Screen | When |
|---|---|
| Main | Everything is fine: status word, pool usage, drive bays, CPU / RAM / hottest disk |
| Alarm | A pool is not healthy, a disk is hot, a pool is nearly full, or TrueNAS raised an error or critical alert. Takes over the screen |
| Job | A scrub or rebuild is running: progress and time left |
| Message | A message arrived on the ntfy topic. The NAS status stays visible in the footer |
| Stale / No data | TrueNAS has not answered for 30 s (dimmed, with data age) or 5 min (full screen) |
| Off | Quiet hours. Alarms and high-priority messages still wake the screen |

Run `wtrlcd preview` to write every screen as a PNG from made-up data.

Design rules: one thought per screen, no animation, dark background, a clock without seconds,
bays drawn in physical order, and every status has a word and a shape as well as a colour.

## How it works

```
TrueNAS API (read-only key) ──┐
                              ├─► model ─► renderer (Pillow) ─► RGB565 ─► /dev/ttyACM0 ─► LCD
ntfy topic (HTTPS stream) ────┘
```

- **Data** comes from the TrueNAS middleware API over WebSocket (JSON-RPC 2.0, `wss://<host>/api/current`).
  Only read calls are made: `system.info`, `pool.query`, `pool.dataset.query`, `disk.query`,
  `disk.temperatures`, `alert.list`, `interface.query`, `reporting.netdata_get_data`.
  No `zpool`, `smartctl` or host tools, so the container needs no privileges.
- **The panel** is a 960 × 376 USB CDC serial device (`0416:90a1`). The driver sends a full frame once
  and afterwards only the 47-byte chunks that changed.
- **ntfy** messages are followed with the JSON stream endpoint. They are display-only text.

## Custom messages

```bash
curl -H "Title: Dinner" -d "Dinner is ready." "https://ntfy.sh/${WTRLCD_NTFY_TOPIC:?set your topic first}"
curl -H "Priority: 5" -d "Backup failed." "https://ntfy.sh/${WTRLCD_NTFY_TOPIC:?set your topic first}"
```

| ntfy priority | On screen for | During quiet hours |
|---|---|---|
| 1–2 | 30 s | Not shown |
| 3 (default) | 60 s | Not shown |
| 4 | 5 min | Shown |
| 5 | 15 min | Shown |

Titles are cut at 60 characters and bodies at 280. Control characters are removed.
The bundled font has no emoji and no CJK glyphs.

**Security.** On a public ntfy server, anyone who knows the topic name can write to your screen and
read your messages. Use a long random topic name, or a server with access control and
`WTRLCD_NTFY_TOKEN`. Message text is never interpreted as a command.

## Configuration

Set the TrueNAS URL to a `wss://` hostname reachable from the container and covered by the NAS certificate.
For a private CA, place its public PEM certificate in the app directory as `ca.pem` and uncomment
both CA lines in the Compose example. Keep TLS verification enabled.

Map each installed disk’s serial number to its physical bay in `[bays]`, counted from the left starting at 1.
The display uses this map for bay indicators and disk temperature warnings. Set the quiet hours in
local time and the container’s `TZ` to match. [Sample configuration](examples/config.toml)

## Running

### Preview on a workstation

Clone the repository and run the following with [uv](https://docs.astral.sh/uv/) installed.
The preview renders sample data into `preview/` and runs without a NAS, panel or API key.

```bash
git clone https://github.com/xd-ventures/wtr-max-lcd.git
cd wtr-max-lcd
uv sync --locked
uv run wtrlcd preview
uv run pytest
```

For live data over SSH, save this as `config.local.toml`, using an account that can run
`midclt` with SSH key authentication. Run `uv run wtrlcd once -c config.local.toml --out live.png`
for one snapshot or `uv run wtrlcd run -c config.local.toml` for ongoing updates.

```toml
[truenas]
ssh = "truenas_admin@nas.example.org"
[panel]
preview_file = "preview/live-run.png"
```

### Install on TrueNAS 25.10

1. Enable Apps and select an apps pool. Copy the source tree to the WTR Max. From its repository root
   on the NAS, build the local image with `sudo docker build -t wtrlcd:local .`.
2. Create an app directory on a persistent dataset outside the source tree. The example uses
   `/mnt/POOL/wtrlcd`. Replace this with your actual directory throughout the Compose file.
   Copy `examples/config.toml` there as `config.toml`, edit it as described above, and ensure the
   container user (UID 10001) can read it.
3. Create an API key for a dedicated TrueNAS user in the read-only administrators group.
   In the app directory, create a mode-600 `.env` file with `WTRLCD_TRUENAS_API_KEY=your-key`.
   To receive messages, add `WTRLCD_NTFY_TOPIC=your-topic` and, for an authenticated topic,
   `WTRLCD_NTFY_TOKEN=your-token` on separate lines. Omitting the topic disables ntfy.
4. On the NAS, run `ls -l /dev/serial/by-id/` to locate the panel. Run
   `stat -Lc '%g' /dev/serial/by-id/usb-Synwit_USB_Virtual_COM-if00` with its actual path.
   Set the left side of the Compose device mapping to that path and `group_add` to the numeric group
   printed by `stat`. The app opens the mapped device at `/dev/wtrlcd`.
5. In **Apps → Discover Apps → ⋮ → Install via YAML**, name the app `wtrlcd` and paste your edited
   Compose file. Click **Save**, then check the app logs if the display stays blank outside quiet hours.
   [Compose example](examples/compose.yaml) · [TrueNAS custom app guide](https://apps.truenas.com/managing-apps/installing-custom-apps/)

## What is tested

| Part | State |
|---|---|
| RGB565 conversion, frame layout, changed-chunk logic | Unit tests against the byte layout documented by aoostar-rs |
| Status rules, quiet hours, staleness, message timing, config | Unit tests |
| TrueNAS data over SSH (`midclt`) | Run against TrueNAS 25.10.8 |
| TrueNAS WebSocket transport | Running against 25.10.8 with an API key for a user in the read-only administrators group |
| ntfy subscription | Round trip against ntfy.sh |
| Serial driver on the real panel | On, off, full frame (0.93 s) and partial frames acknowledged by the panel; picture checked by eye |
| Project Docker image | Linux/amd64 build tested as UID 10001 with a read-only root filesystem. Rendered all sample screens and polled a local TLS test server. |
| Hardware deployment | TrueNAS 25.10.8 custom app tested with a `python:3.13-slim` image and the source mounted read-only. The project image still awaits a hardware test. |

## Known limits

- If the process is killed hard, the panel keeps the last image. A clean stop switches the panel off,
  and the clock on every screen shows whether the picture is current. The panel has no timeout of its own.
- No brightness control is known for this panel, only on and off.
- Long SMART self-tests are not shown: TrueNAS 25.10 has no API for their progress.
- Panel orientation is assumed to be 960 wide. `rotate = 180` exists; other rotations do not.
- TrueNAS 25.10 on a WTR Max exposes no fan speeds.

## The panel protocol

The vendor does not document the protocol. This project follows the reverse-engineered description
from [aoostar-rs](https://github.com/zehnm/aoostar-rs) by Markus Zehnder (MIT OR Apache-2.0),
and sends the same bytes in the same order as its reference implementation.

Their warning applies here too: a wrong byte sequence can hang the display firmware until the
machine is power-cycled, and could in principle damage it. This driver sends only the documented
commands (on, off, image start / chunk / end).

## Licence

You can use the wtrlcd code under either the [MIT License](LICENSE-MIT) or the
[Apache License 2.0](LICENSE-APACHE). The bundled DejaVu fonts carry their own
[license](src/wtrlcd/fonts/LICENSE-DejaVu.txt). [Third-party notices](THIRD-PARTY-NOTICES.md)
