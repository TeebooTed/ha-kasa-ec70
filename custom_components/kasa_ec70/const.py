"""Constants for the Kasa EC70 recorder."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "kasa_ec70"
MANUFACTURER = "TP-Link"

CONF_EMAIL = "email"
CONF_AUTH_MODE = "auth_mode"
CONF_FOLDER = "folder"

# Options
CONF_SENSITIVITY = "sensitivity"
CONF_MOTION_FPS = "motion_fps"
CONF_PRE_ROLL = "pre_roll"
CONF_POST_ROLL = "post_roll"
CONF_MAX_CLIP = "max_clip"
CONF_MAX_TOTAL_MIN = "max_total_minutes"
CONF_MAX_AGE_H = "max_age_hours"
CONF_AUDIO = "audio"
CONF_KEYFRAMES_ONLY = "keyframes_only"
CONF_IGNORE_AREAS = "ignore_areas"
CONF_NOTIFY_ENABLED = "notify_enabled"
CONF_NOTIFY_SERVICE = "notify_service"
CONF_NOTIFY_ON = "notify_on"

NOTIFY_MOTION = "motion_started"
NOTIFY_CLIP = "clip_saved"
NOTIFY_CHOICES = [NOTIFY_MOTION, NOTIFY_CLIP]

DEFAULTS = {
    CONF_SENSITIVITY: 2.0,
    CONF_MOTION_FPS: 3.0,
    CONF_PRE_ROLL: 5,
    CONF_POST_ROLL: 10,
    CONF_MAX_CLIP: 300,
    CONF_MAX_TOTAL_MIN: 60,
    CONF_MAX_AGE_H: 0,
    CONF_AUDIO: True,
    CONF_KEYFRAMES_ONLY: False,
    CONF_IGNORE_AREAS: "",
    CONF_NOTIFY_ENABLED: True,
    CONF_NOTIFY_SERVICE: "",
    CONF_NOTIFY_ON: [NOTIFY_CLIP],
}

# Settings screen layout: section -> option keys, in display order.
OPTION_SECTIONS = {
    "storage": [CONF_FOLDER, CONF_MAX_TOTAL_MIN, CONF_MAX_AGE_H],
    "motion": [CONF_SENSITIVITY, CONF_IGNORE_AREAS, CONF_MOTION_FPS, CONF_KEYFRAMES_ONLY],
    "clips": [CONF_PRE_ROLL, CONF_POST_ROLL, CONF_MAX_CLIP, CONF_AUDIO],
    "notifications": [CONF_NOTIFY_ENABLED, CONF_NOTIFY_SERVICE, CONF_NOTIFY_ON],
}

# Options applied on the fly. Changing any other option reloads the integration.
LIVE_OPTIONS = {
    CONF_SENSITIVITY, CONF_MOTION_FPS, CONF_PRE_ROLL, CONF_POST_ROLL, CONF_MAX_CLIP,
    CONF_MAX_TOTAL_MIN, CONF_MAX_AGE_H, CONF_AUDIO, CONF_IGNORE_AREAS,
    CONF_NOTIFY_ENABLED, CONF_NOTIFY_SERVICE, CONF_NOTIFY_ON,
}

RECORD_NOW_SECONDS = 30
# Validity of the signed live-feed URL handed to HA's stream reader.
LIVE_URL_EXPIRY = timedelta(days=1)

EVENT_MOTION = f"{DOMAIN}_motion"
EVENT_CLIP_SAVED = f"{DOMAIN}_clip_saved"

STATUS_CONNECTING = "connecting"
STATUS_STREAMING = "streaming"
STATUS_RECONNECTING = "reconnecting"
STATUS_AUTH_FAILED = "auth_failed"
STATUSES = [STATUS_CONNECTING, STATUS_STREAMING, STATUS_RECONNECTING, STATUS_AUTH_FAILED]

PLATFORMS = ["camera", "binary_sensor", "sensor", "switch", "button", "event", "number", "image"]
