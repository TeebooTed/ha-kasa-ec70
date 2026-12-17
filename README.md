<p align="center"><img src="docs/assets/banner.png" alt="Kasa EC70 Recorder banner" width="100%"></p>

<h1 align="center">Kasa EC70 Recorder for Home Assistant</h1>

<p align="center"><strong>Live view and motion-activated loop recording for the TP-Link Kasa EC70, saved to any folder Home Assistant can write to, with no cloud.</strong></p>

<p align="center">A project of nDessk</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/github/license/TeebooTed/ha-kasa-ec70"></a>
  <a href="https://github.com/TeebooTed/ha-kasa-ec70/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/TeebooTed/ha-kasa-ec70"></a>
  <a href="custom_components/kasa_ec70"><img alt="Language: Python" src="https://img.shields.io/github/languages/top/TeebooTed/ha-kasa-ec70?logo=python&amp;logoColor=white"></a>
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=TeebooTed&amp;repository=ha-kasa-ec70&amp;category=integration"><img alt="HACS: Default" src="https://img.shields.io/badge/HACS-Default-41BDF5?logo=homeassistantcommunitystore&amp;logoColor=white"></a>
  <a href="https://github.com/TeebooTed/ha-kasa-ec70/actions/workflows/validate.yml"><img alt="Validate" src="https://github.com/TeebooTed/ha-kasa-ec70/actions/workflows/validate.yml/badge.svg"></a>
  <a href="https://github.com/TeebooTed/ha-kasa-ec70/actions/workflows/tests.yml"><img alt="Tests" src="https://github.com/TeebooTed/ha-kasa-ec70/actions/workflows/tests.yml/badge.svg"></a>
</p>

**Contents:** [Overview](#overview) · [Features](#features) · [Quick start](#quick-start) · [Configuration](#configuration) · [Usage](#usage) · [How it works](#how-it-works) · [Project structure](#project-structure) · [Good to know](#good-to-know) · [Development](#development) · [Roadmap](#roadmap) · [Contributing](#contributing) · [License](#license) · [Acknowledgements](#acknowledgements)

## Overview

This is a custom Home Assistant integration for the TP-Link Kasa EC70 (and likely other Kasa cameras with the same local stream, such as the KC100, KC200 and EC71; only the EC70 has been tested). Kasa cameras have no RTSP, and their built-in motion alerts only go to TP-Link's cloud. This integration connects to the camera's own local stream instead and does the recording itself. Everything stays on your network. Nothing goes through TP-Link's cloud.

## Features

- **Live view** in Home Assistant, with audio.
- **Motion-activated recording** to any folder Home Assistant can write to, including a NAS.
- **Pre-roll:** clips include a few seconds **before** the motion started.
- **Loop storage:** keeps at most 60 minutes of footage (adjustable) and deletes the oldest clips to make room. Optionally also deletes clips older than a set age.
- **Areas to ignore:** mask out a busy street, a tree or a TV so they don't trigger clips.
- **Manual recording:** a button records a 30-second clip on demand.
- **Phone notifications** when motion starts, when a clip is saved, or both. Clip notifications show the thumbnail.
- **Events and entities** for automations and the Logbook.
- **Repairs** entries and a **diagnostics download** with your email and password removed.
- **Low-CPU mode** for small machines such as a Raspberry Pi.

### Entities

| Entity | |
|---|---|
| `camera.kasa_ec70_<ip>` | Live view; still image; shows *recording* while a clip is being written |
| `binary_sensor.…_motion` | On while motion is detected (attribute `score`: % of the picture that changed) |
| `binary_sensor.…_recording` | On while a clip is being written |
| `binary_sensor.…_stream_connected` | Connection state, frame rate, resolution, last error |
| `sensor.…_last_clip` | Time of the last clip; attributes: file path, media URL, thumbnail, duration |
| `sensor.…_stored_footage` | Minutes of footage currently kept, number of clips, the limit |
| `switch.…_motion_recording` | Turn motion recording off (e.g. while you're home). Live view keeps working |
| `button.…_record_30_seconds` | Record a clip now |
| `event.…_activity` | `motion_started` and `clip_saved` events, which also appear in the Logbook |
| `switch.…_notifications` | Pause or resume the integration's phone notifications |
| `number.…_motion_threshold` | How much of the picture must change to count as motion |
| `number.…_footage_limit` | The loop limit, in minutes |
| `image.…_motion_areas` | The latest picture with the *areas to ignore* shaded red, on a labelled 10 % grid |
| `select.…_mode` | Home / Away / Night / Off. See [Modes](#modes) |
| `sensor.…_frame_rate`, `_video_bitrate`, `_stream_reconnects` | Stream health (diagnostic) |
| `sensor.…_wi_fi_signal` | Wi-Fi signal in dBm, only if the camera answers the Kasa protocol on port 9999 |

The notifications switch, motion threshold and footage limit are settings you can also change from a dashboard. They appear under *Configuration* on the device page and take effect immediately, without dropping the camera connection.

Clips are saved as `<folder>/YYYY-MM-DD/HH-MM-SS.mp4`, with a `.jpg` thumbnail beside each one. If the folder is under `/media`, browse them in **Media > Kasa EC70 clips**, by camera and day, with thumbnails and durations.

Event bus events for automations: `kasa_ec70_motion` and `kasa_ec70_clip_saved` (with `path`, `media_content_id`, `thumbnail`, `duration`).

## Quick start

### Requirements

- Home Assistant 2025.4 or newer (from `hacs.json`).
- A Kasa EC70 camera on your local network, with a fixed IP address (use a DHCP reservation in your router).
- Your Kasa account email and password (the account you use in the Kasa app).
- A folder Home Assistant can write to, such as a NAS share added in Home Assistant. See step 1.
- The Python packages `av` (19.0.0 or newer) and `numpy` (2.3.2 or newer), which Home Assistant installs automatically from the integration manifest.

### 1. Connect your NAS (skip to save clips on the Home Assistant machine)

*Settings > System > Storage > Add network storage*. Give it a name (e.g. `nas`), choose **Media** as the usage, and enter the share's server, path and credentials. It appears in Home Assistant as `/media/nas`.

<!-- ha-marketplace:exclude-start -->

### 2. Install

**Kasa EC70 Recorder by nDessk** is in the default HACS catalog, which the Home Assistant Marketplace and HACS both use. Search for **Kasa EC70 Recorder**, download it, and restart Home Assistant. Then add the camera under *Settings > Devices & services* (step 3).

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=TeebooTed&repository=ha-kasa-ec70&category=integration)

**Home Assistant Marketplace** (Home Assistant 2026.11 and newer, which has HACS built in): go to *Settings > Marketplace*, search for **Kasa EC70 Recorder**, open it and select *Install*. Restart Home Assistant. See the [2026.11 release notes](https://www.home-assistant.io/blog/2026/11/04/release-202611/).

**HACS** (Home Assistant 2026.10 and older):

1. In Home Assistant, open **HACS**.
2. Search for **Kasa EC70 Recorder**, open it and download it.
3. Restart Home Assistant.

**Custom repository.** For a pre-release, or if you don't see it in search yet:

1. In Home Assistant, open **HACS**.
2. Open the menu (⋮) in the top right and choose **Custom repositories**.
3. Paste `https://github.com/TeebooTed/ha-kasa-ec70` as the repository and choose **Integration** as the type, then select **Add**.
4. Find **Kasa EC70 Recorder** in HACS, select it and download it.
5. Restart Home Assistant.

On Home Assistant 2026.11 and newer: go to *Settings > Marketplace*, select **Add from link**, and enter `https://github.com/TeebooTed/ha-kasa-ec70`. Then open **Kasa EC70 Recorder** and select *Install*. Adding a repository this way requires connecting a GitHub account.

**Manual**

1. Download this repository (or the [latest release](https://github.com/TeebooTed/ha-kasa-ec70/releases/latest)).
2. Copy the `custom_components/kasa_ec70` folder into the `custom_components` folder of your Home Assistant configuration directory.
3. Restart Home Assistant.

<!-- ha-marketplace:exclude-end -->

### 3. Add the camera

Home Assistant usually finds the camera by itself and shows **Kasa camera found** under *Settings > Devices & services*; select *Add*. Otherwise use *Settings > Devices & services > Add integration > Kasa EC70 Recorder*. You'll be asked for:

- **IP address**: give the camera a fixed IP in your router first.
- **Kasa account email / password**: the account you use in the Kasa app.
- **Recording folder**: e.g. `/media/nas/kasa_ec70`. Each camera needs its own folder.

## Configuration

*Settings > Devices & services > Kasa EC70 Recorder by nDessk > ⚙ (Configure)*. Settings are grouped into sections, each with a short explanation under every field. Changes take effect immediately, without dropping the camera connection. Only changing the recording folder or low-CPU mode reconnects.

**Storage**

| Setting | Default | |
|---|---|---|
| Recording folder | as set up | Each camera needs its own folder. Changing it checks that Home Assistant can write there |
| Keep at most | 60 min | The loop limit. After each clip, the oldest clips are deleted until the total is under it |
| Also delete clips older than | 0 (off) | Optional age limit on top of the loop |

**Motion detection**

| Setting | Default | |
|---|---|---|
| Motion threshold | 2 % | How much of the picture must change. Lower is more sensitive; raise it if shadows or trees trigger clips |
| Areas to ignore | none | Rectangles where motion doesn't count. See *Areas to ignore* below |
| Checks per second | 3 | |
| Low-CPU mode | off | Compares only keyframes (every 1–2 s). Use it on a Raspberry Pi if CPU is high |

**Clips**

| Setting | Default | |
|---|---|---|
| Include before motion | 5 s | Pre-roll. Clips start at the keyframe before this point, so they can start 1–2 s earlier |
| Keep recording after motion stops | 10 s | Motion within this window extends the same clip |
| Split clips longer than | 5 min | Long activity becomes several clips, so the loop can trim in small steps |
| Record audio | on | |

**Phone notifications**

| Setting | Default | |
|---|---|---|
| Send notifications | on | Also a switch on the device page |
| Notify with | none | Your phone's `notify.mobile_app_…` action |
| Notify when | A clip is saved | *Motion starts* is fastest; *A clip is saved* comes with the thumbnail |
| Wait between notifications | 60 s | Per kind of alert. 0 sends every one |
| Add buttons to notifications | on | View live, Record 30 s, Pause alerts 1 h |

**Modes** (see [Modes](#modes)): *Follow these people*, night start and end, and for Home, Away and Night whether to notify and whether to record motion.

**Event log** (collapsed until turned on; see [Event log](#event-log)): *Write an event log* (off), the *Log folder* (e.g. `/media/kasa_ec70_logs`) and *Keep logs for* (default 14 days).

**Other places to change things**

- **Camera got a new IP address?** Home Assistant notices on its own (from your network's DHCP) and follows it, once it has seen the camera's network address. **Changed your Kasa password,** or the address wasn't picked up? Use *⋮ > Reconfigure* on the integration's entry. Settings, clips and entities are kept.
- **Something not working?** *⋮ > Download diagnostics* gives a file with the connection state, frame rate, settings and storage totals, with your email and password removed. Attach it to an issue.

## Usage

### Notifications

The simplest way is built in: in the settings, choose your phone under *Phone notifications* and whether to be told when motion starts, when a clip is saved, or both. Clip notifications show the clip's thumbnail.

- **Wait between notifications** (default 60 s, separately for motion and clip alerts) stops a burst of alerts from a busy scene. Clips are still saved.
- **Buttons on the notification** (Home Assistant phone app): **View live**, **Record 30 s**, and **Pause alerts 1 h**. The pause shows as `paused_until` on the *Notifications* switch; turning the switch on again ends it.

To build your own instead, use the events, or the *Clip alert* blueprint below. For example:

```yaml
alias: Porch clip saved
triggers:
  - trigger: event
    event_type: kasa_ec70_clip_saved
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: Porch camera
      message: "Motion clip ({{ trigger.event.data.duration | round(0) }} s)"
      data:
        image: /api/camera_proxy/camera.kasa_ec70_<ip>
```

### Modes

The **Mode** control on the device page switches the camera between **Home**, **Away** and **Night**. Each mode works like a scene: it sets, once, whether you get notifications and whether motion is recorded. You can still change either by hand afterwards; the next mode change sets them again. **Off** leaves everything as it is.

| | Notifications | Record motion |
|---|---|---|
| Home (default) | off | off |
| Away (default) | on | on |
| Night (default) | on | on |

Change these in the *Modes* section of the integration's settings (see [Configuration](#configuration)). To switch automatically, choose people (or device trackers, zones, occupancy sensors) under *Follow these people*: Away when none of them is home, otherwise Home, or Night between the night times. To keep several cameras in the same mode, including a Tapo C460, use the *keep modes in sync* blueprint.

### Blueprints and dashboard

| Blueprint | Import |
|---|---|
| **Clip alert**: notification with the clip's thumbnail, optionally only when nobody is home or for clips longer than N seconds | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FTeebooTed%2Fha-kasa-ec70%2Fblob%2Fmain%2Fblueprints%2Fautomation%2FTeebooTed%2Fkasa_ec70_clip_alert.yaml) |
| **Keep camera modes in sync**: one camera's mode sets the others (works with the Tapo C460 integration too) | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FTeebooTed%2Fha-kasa-ec70%2Fblob%2Fmain%2Fblueprints%2Fautomation%2FTeebooTed%2Fcamera_modes_sync.yaml) |

**Dashboard card:** [`dashboards/kasa_ec70_card.yaml`](dashboards/kasa_ec70_card.yaml) is a ready card with live view, the mode, motion/recording state, quick toggles, recording details and a 24-hour log. Edit a dashboard, *Add card > Manual*, paste it, and replace `kasa_ec70_192_168_1_40` with your camera's name.

### Areas to ignore

A busy street, a tree in the wind or a TV in view will keep triggering clips. Mark those parts of the picture and motion there is ignored.

1. Open the camera's device page and look at the **Motion areas** image (under *Diagnostic*). It shows the latest picture with a grid every 10 %, numbered along the top and left edges.
2. Read off the rectangle you want to ignore: its **left, top, right and bottom** edges, in percent of the picture.
3. Enter it under *Settings > Motion detection > Areas to ignore*. Separate several rectangles with semicolons, or put each on its own line.
4. Save, then reload the Motion areas image. The ignored areas are shaded red.

Examples:

| Enter | Ignores |
|---|---|
| `0,0,100,30` | The top 30 % of the picture (sky, a road in the distance) |
| `70,0,100,100` | The right 30 % |
| `0,0,100,30; 70,30,100,100` | Both |

The motion threshold then applies to the part of the picture you didn't exclude, so 2 % means 2 % of the watched area. Changes take effect immediately, without dropping the camera connection.

### Event log

Turn on *Event log* (under **Settings**, off by default) to write a row to a CSV file for every motion start and saved clip. It's meant for tuning and analysis: reviewing what the camera reported over days or weeks, or charting it in a spreadsheet.

- **Where:** one file per day, `<folder>/kasa_ec70_events_YYYY-MM-DD.csv`. Use an absolute path such as `/media/kasa_ec70_logs`, separate from your clips.
- **Columns:** `timestamp_local`, `timestamp_utc`, `camera`, `model`, `event_kind` (`motion_started` or `clip_saved`), `alarm_type`, `labels`, `events_1`, `motion_score_pct`, `clip_file`, `clip_duration_s`, `person`, `person_confidence`, `record_lag_s`, `raw`. The Tapo C460 integration writes the same columns, so logs from both cameras concatenate cleanly. Columns that don't apply to this camera stay empty.
- **Retention:** the newest *Keep logs for* daily files are kept (default 14); older files are deleted automatically. Only files this integration wrote (`kasa_ec70_events_*.csv`) are ever deleted.
- **Scope:** this logs only what the integration itself sees. It does not include anything you score by hand. Writing the log doesn't touch the camera.

### Repairs

Problems that need your attention appear under *Settings > System > Repairs*, with what to check. Each clears by itself once the problem is gone:

- **Can't save clips**: the recording folder isn't writable, for example the NAS is offline or full. Motion is still detected, but nothing is saved.
- **Camera stream down**: no video for 10 minutes, so nothing is being recorded.

A rejected Kasa password shows up as a request to sign in again on the integration's entry.

## How it works

Kasa cameras have no RTSP. They serve their own stream on port 19443, signed in with your Kasa account. This integration keeps one connection to it open and:

1. checks the picture for motion a few times a second,
2. holds the last few seconds of video in memory,
3. when motion starts, writes that buffer plus everything until motion stops to an `.mp4`,
4. trims the folder back to the footage limit after every clip.

Video is copied as-is (no re-encoding), so quality is the camera's own and the CPU cost is mostly the motion check. Audio is converted to AAC so clips play in browsers and on phones.

## Project structure

```text
ha-kasa-ec70/
├── custom_components/kasa_ec70/
│   ├── __init__.py        # Integration setup and teardown
│   ├── manifest.json      # Domain, requirements and version
│   ├── config_flow.py     # Setup, reconfigure and settings (options) flows
│   ├── device.py          # Keeps the camera stream connected and bridges the media worker to Home Assistant
│   ├── eventlog.py        # Optional CSV log of motion and saved clips
│   ├── kasa_stream.py     # Reader for the camera's local HTTPS stream
│   ├── kasa_info.py       # Kasa protocol (port 9999) system info, e.g. Wi-Fi signal
│   ├── media.py           # Motion detection, pre-roll buffer, clip recording, live feed
│   ├── live.py            # Local MPEG-TS feed served to Home Assistant
│   ├── media_source.py    # Media browser for saved clips
│   ├── modes.py           # Home / Away / Night modes, following presence
│   ├── camera.py          # Camera entity: live view and stills
│   ├── binary_sensor.py   # Motion, recording and stream-connected sensors
│   ├── sensor.py          # Last clip and stored footage
│   ├── switch.py          # Motion recording and notifications switches
│   ├── button.py          # Record 30 seconds
│   ├── number.py          # Motion threshold and footage limit
│   ├── event.py           # Motion and clip-saved events (Logbook)
│   ├── image.py           # Motion areas preview image
│   ├── issues.py          # Repairs entries
│   ├── diagnostics.py     # Diagnostics download
│   ├── entity.py          # Shared base entity
│   ├── const.py           # Options and defaults
│   ├── strings.json       # UI strings
│   ├── translations/      # English translation
│   └── brand/             # Integration icons
├── blueprints/automation/ # Ready-made automations (import buttons in this README)
├── dashboards/            # Example dashboard card
├── docs/assets/           # Banner and social preview graphics
├── tests/                 # Pytest suite with a fake EC70 camera
├── .github/workflows/     # Validation and test workflows
├── hacs.json              # HACS metadata (minimum Home Assistant version)
├── pytest.ini
├── LICENSE
└── README.md
```

## Good to know

- **Recording folder: use a dedicated folder.** Give each camera its own empty folder, e.g. `/media/kasa_ec70`. When the loop limit is reached, the integration deletes the oldest clips to make room. Since 0.2.0 it only deletes its own clips, meaning files named like `YYYY-MM-DD/HH-MM-SS.mp4` (or `HH-MM-SS_n.mp4`) and their `.jpg` thumbnails, inside day folders; other files are left alone. Still, don't point it at a folder that holds other videos or photos you care about.
- **CPU load.** The integration keeps the camera stream open all the time and checks the picture for motion a few times a second. On a Home Assistant Green (HA Core 2026.11.3) with one EC70, Home Assistant Core used about 4–5 % CPU with the integration running, up from under 1 % before it was installed. If CPU is a concern, turn on *Low-CPU mode* in the settings.
- **Live view is authenticated.** The internal live feed (`/api/kasa_ec70/live/…`) requires Home Assistant authentication. Home Assistant's own stream reader gets a URL signed by Home Assistant, so the live view in the HA frontend keeps working.
- **Motion detection is picture-based.** The camera's own motion alerts only go to TP-Link's cloud, so the integration compares frames itself. Anything that changes the picture can trigger it: people, pets, car headlights, shadows. Sudden whole-picture changes, like lights switching on or night-vision kicking in, are ignored.
- **The loop limit counts finished clips.** While a clip is being written the folder can briefly hold up to one clip more than the limit.
- **If the NAS is offline at startup**, the integration retries until the folder is writable again.
- **Firmware updates could break it.** TP-Link doesn't officially support this local stream.

### Debug logging

```yaml
logger:
  logs:
    custom_components.kasa_ec70: debug
```

### Supported devices and firmware

| Model | Firmware | Tested by | Live view | Motion recording |
|---|---|---|---|---|
| Kasa EC70 | Not recorded | Maintainer, Home Assistant Green, HA Core 2026.11.3 | Yes | Yes (record button and picture-based motion) |

Features added in 0.4.0 and 0.5.0 were tested against a simulated camera only. Other Kasa cameras that use the same local stream (such as the KC100, KC200 and EC71) and other firmware versions haven't been tested. Reports are welcome.

## Development

Install the test dependencies and run the suite:

```bash
pip install pytest-homeassistant-custom-component av numpy pillow PyTurboJPEG
pytest
```

The tests run a fake EC70 that serves real H.264 and G.711 over HTTPS (both the plain and chunked body formats the Kasa models use). They cover sign-in, motion detection, pre-roll, clip contents, the live feed and that it requires authentication, the recording switch, the record button, re-authentication, the loop and age limits, that clean-up never deletes files the integration didn't create, the sectioned settings and reconfigure screens, settings applied without reconnecting, the dashboard controls, built-in notifications (with cooldown, buttons and pause), modes (by hand and following presence), discovery (new camera, other TP-Link devices ignored, IP change followed without losing entities), the media browser, the health and Wi-Fi sensors (including the Kasa protocol), the blueprints and dashboard example, diagnostics, areas to ignore (parsing, motion suppressed inside them, the preview image) and the Repairs entries.

Two GitHub Actions workflows run on the repository: **Tests** (the pytest suite) and **Validate** (integration validation). Their status badges are at the top of this page.

## Roadmap

These known gaps are documented in this README and are the natural next steps:

- Test the 0.4.0 and 0.5.0 features (areas to ignore, Repairs, modes, blueprints) against real hardware. They have only been tested against a simulated camera so far.
- Test other Kasa cameras that use the same local stream (KC100, KC200, EC71) and other firmware versions.

## Contributing

Contributions are welcome.

- **Bug and compatibility reports:** [open an issue](https://github.com/TeebooTed/ha-kasa-ec70/issues) with the camera model, firmware version and Home Assistant version. Please remove passwords, email addresses, IP addresses and MAC addresses from logs and screenshots first, and attach the diagnostics file (*⋮ > Download diagnostics*) if you can.
- **Pull requests:** please add or update tests for behavior changes. See [Development](#development).

## License

Released under the [MIT License](LICENSE).

## Acknowledgements

Thanks to the [Home Assistant](https://www.home-assistant.io/) and [HACS](https://hacs.xyz/) projects, and to the maintainers of [PyAV](https://github.com/PyAV-Org/PyAV) and [NumPy](https://numpy.org/), which this integration uses for video handling and motion detection.
