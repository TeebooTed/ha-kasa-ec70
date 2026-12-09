<p align="center"><img src="custom_components/kasa_ec70/brand/icon.png" alt="nDescc" width="96"></p>

# Kasa EC70 Recorder for Home Assistant

**nDescc is a project of TeebooTed.**

[![Validate](https://github.com/TeebooTed/ha-kasa-ec70/actions/workflows/validate.yml/badge.svg)](https://github.com/TeebooTed/ha-kasa-ec70/actions/workflows/validate.yml)
[![Tests](https://github.com/TeebooTed/ha-kasa-ec70/actions/workflows/tests.yml/badge.svg)](https://github.com/TeebooTed/ha-kasa-ec70/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A custom integration for the TP-Link Kasa EC70 (and likely other Kasa cameras with the same local stream, such as the KC100, KC200 and EC71). It gives you:

- **Live view** in Home Assistant, with audio.
- **Motion-activated recording** to any folder Home Assistant can write to, including a NAS.
- **Loop storage**: keeps at most 60 minutes of footage (adjustable) and deletes the oldest clips to make room.
- Clips include a few seconds **before** the motion started.

Everything stays on your network. Nothing goes through TP-Link's cloud.

## How it works

Kasa cameras have no RTSP. They serve their own stream on port 19443, signed in with your Kasa account. This integration keeps one connection to it open and:

1. checks the picture for motion a few times a second,
2. holds the last few seconds of video in memory,
3. when motion starts, writes that buffer plus everything until motion stops to an `.mp4`,
4. trims the folder back to the footage limit after every clip.

Video is copied as-is (no re-encoding), so quality is the camera's own and the CPU cost is mostly the motion check. Audio is converted to AAC so clips play in browsers and on phones.

## Setup

### 1. Connect your NAS (skip to save clips on the Home Assistant machine)

*Settings > System > Storage > Add network storage*. Give it a name (e.g. `nas`), choose **Media** as the usage, and enter the share's server, path and credentials. It appears in Home Assistant as `/media/nas`.

### 2. Install

**Marketplace (Home Assistant 2026.11 and newer, which has HACS built in):** go to *Settings > Marketplace*, select **Add from link**, and enter `https://github.com/TeebooTed/ha-kasa-ec70`. Then open **Kasa EC70 Recorder** and select *Install*. Adding a custom repository this way requires connecting a GitHub account. See the [2026.11 release notes](https://www.home-assistant.io/blog/2026/11/04/release-202611/).

**HACS (installed as a custom integration on older versions):** HACS > ⋮ > Custom repositories > add this repo as *Integration*, install **Kasa EC70 Recorder**, restart Home Assistant.

**Manual:** copy `custom_components/kasa_ec70` into your `config/custom_components/` folder and restart.

### 3. Add the camera

Home Assistant usually finds the camera by itself and shows **Kasa camera found** under *Settings > Devices & services*; select *Add*. Otherwise use *Add integration > Kasa EC70 Recorder*. You'll be asked for:

- **IP address**: give the camera a fixed IP in your router first.
- **Kasa account email / password**: the account you use in the Kasa app.
- **Recording folder**: e.g. `/media/nas/kasa_ec70`. Each camera needs its own folder.

Requires Home Assistant 2025.4 or newer.

## What you get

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
| `select.…_mode` | Home / Away / Night / Off. See *Modes* |
| `sensor.…_frame_rate`, `_video_bitrate`, `_stream_reconnects` | Stream health (diagnostic) |
| `sensor.…_wi_fi_signal` | Wi-Fi signal in dBm, only if the camera answers the Kasa protocol on port 9999 |

The last three are settings you can also change from a dashboard. They appear under *Configuration* on the device page and take effect immediately, without dropping the camera connection.

Clips are saved as `<folder>/YYYY-MM-DD/HH-MM-SS.mp4`, with a `.jpg` thumbnail beside each one. If the folder is under `/media`, browse them in **Media > Kasa EC70 clips**, by camera and day, with thumbnails and durations.

Event bus events for automations: `kasa_ec70_motion` and `kasa_ec70_clip_saved` (with `path`, `media_content_id`, `thumbnail`, `duration`).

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
        image: /api/camera_proxy/camera.kasa_ec70_192_168_1_40
```

## Modes

The **Mode** control on the device page switches the camera between **Home**, **Away** and **Night**. Each mode works like a scene: it sets, once, whether you get notifications and whether motion is recorded. You can still change either by hand afterwards; the next mode change sets them again. **Off** leaves everything as it is.

| | Notifications | Record motion |
|---|---|---|
| Home (default) | off | off |
| Away (default) | on | on |
| Night (default) | on | on |

Change these under *Settings > Modes*. To switch automatically, choose people (or device trackers, zones, occupancy sensors) under *Follow these people*: Away when none of them is home, otherwise Home, or Night between the night times. To keep several cameras in the same mode, including a Tapo C460, use the *keep modes in sync* blueprint.

## Blueprints and dashboard

| Blueprint | Import |
|---|---|
| **Clip alert**: notification with the clip's thumbnail, optionally only when nobody is home or for clips longer than N seconds | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FTeebooTed%2Fha-kasa-ec70%2Fblob%2Fmain%2Fblueprints%2Fautomation%2FTeebooTed%2Fkasa_ec70_clip_alert.yaml) |
| **Keep camera modes in sync**: one camera's mode sets the others (works with the Tapo C460 integration too) | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FTeebooTed%2Fha-kasa-ec70%2Fblob%2Fmain%2Fblueprints%2Fautomation%2FTeebooTed%2Fcamera_modes_sync.yaml) |

**Dashboard card:** [`dashboards/kasa_ec70_card.yaml`](dashboards/kasa_ec70_card.yaml) is a ready card with live view, the mode, motion/recording state, quick toggles, recording details and a 24-hour log. Edit a dashboard, *Add card > Manual*, paste it, and replace `kasa_ec70_192_168_1_40` with your camera's name.

## Settings

*Settings > Devices & services > Kasa EC70 Recorder > ⚙ (Configure)*. Settings are grouped into sections, each with a short explanation under every field. Changes take effect immediately, without dropping the camera connection. Only changing the recording folder or low-CPU mode reconnects.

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

**Modes** (collapsed by default): *Follow these people*, night start and end, and for Home, Away and Night whether to notify and whether to record motion.

**Other places to change things**

- **Camera got a new IP address?** Home Assistant notices on its own (from your network's DHCP) and follows it, once it has seen the camera's network address. **Changed your Kasa password,** or the address wasn't picked up? Use *⋮ > Reconfigure* on the integration's entry. Settings, clips and entities are kept.
- **Something not working?** *⋮ > Download diagnostics* gives a file with the connection state, frame rate, settings and storage totals, with your email and password removed. Attach it to an issue.

## Areas to ignore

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

## Repairs

Problems that need your attention appear under *Settings > System > Repairs*, with what to check. Each clears by itself once the problem is gone:

- **Can't save clips**: the recording folder isn't writable, for example the NAS is offline or full. Motion is still detected, but nothing is saved.
- **Camera stream down**: no video for 10 minutes, so nothing is being recorded.

A rejected Kasa password shows up as a request to sign in again on the integration's entry.

## Things to know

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

## Supported devices and firmware

| Model | Firmware | Tested by | Live view | Motion recording |
|---|---|---|---|---|
| Kasa EC70 | Not recorded | Maintainer, Home Assistant Green, HA Core 2026.11.3 | Yes | Yes (record button and picture-based motion) |

Features added in 0.4.0 and 0.5.0 were tested against a simulated camera only. Other Kasa cameras that use the same local stream (such as the KC100, KC200 and EC71) and other firmware versions haven't been tested. Reports are welcome.

## AI assistance

<!-- TODO: maintainer to reword -->
Built with AI assistance and tested on real hardware by the maintainer.

## Tests

```
pip install pytest-homeassistant-custom-component av numpy pillow PyTurboJPEG
pytest
```

The tests run a fake EC70 that serves real H.264 and G.711 over HTTPS (both the plain and chunked body formats the Kasa models use). They cover sign-in, motion detection, pre-roll, clip contents, the live feed and that it requires authentication, the recording switch, the record button, re-authentication, the loop and age limits, that clean-up never deletes files the integration didn't create, the sectioned settings and reconfigure screens, settings applied without reconnecting, the dashboard controls, built-in notifications (with cooldown, buttons and pause), modes (by hand and following presence), discovery (new camera, other TP-Link devices ignored, IP change followed without losing entities), the media browser, the health and Wi-Fi sensors (including the Kasa protocol), the blueprints and dashboard example, diagnostics, areas to ignore (parsing, motion suppressed inside them, the preview image) and the Repairs entries.

## License

MIT. See [LICENSE](LICENSE).
