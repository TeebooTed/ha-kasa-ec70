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

CONF_NOTIFY_COOLDOWN = "notify_cooldown"
CONF_NOTIFY_ACTIONS = "notify_actions"
CONF_NOTIFY_PAUSED_UNTIL = "notify_paused_until"  # set by "Pause alerts"; not on the form
CONF_MODE = "mode"  # current mode; set by the Mode entity, not on the form
CONF_MODE_PRESENCE = "mode_presence"
CONF_NIGHT_START = "night_start"
CONF_NIGHT_END = "night_end"
CONF_MAC = "mac"
CONF_EVENTLOG_ENABLED = "eventlog_enabled"
CONF_EVENTLOG_FOLDER = "eventlog_folder"
CONF_EVENTLOG_KEEP_DAYS = "eventlog_keep_days"

MODE_OFF = "off"
MODE_HOME = "home"
MODE_AWAY = "away"
MODE_NIGHT = "night"
MODES = [MODE_OFF, MODE_HOME, MODE_AWAY, MODE_NIGHT]
PROFILE_MODES = [MODE_HOME, MODE_AWAY, MODE_NIGHT]
PAUSE_SECONDS = 3600
ACTION_PREFIX = "KASA_EC70"


def mode_key(mode: str, setting: str) -> str:
    """Option key for one mode's setting, e.g. away_record."""
    return f"{mode}_{setting}"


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
    CONF_EVENTLOG_ENABLED: False,
    CONF_EVENTLOG_FOLDER: "/media/kasa_ec70_logs",
    CONF_EVENTLOG_KEEP_DAYS: 14,
    CONF_NOTIFY_COOLDOWN: 60,
    CONF_NOTIFY_ACTIONS: True,
    CONF_NOTIFY_PAUSED_UNTIL: 0,
    CONF_MODE: MODE_OFF,
    CONF_MODE_PRESENCE: [],
    CONF_NIGHT_START: "22:00:00",
    CONF_NIGHT_END: "06:00:00",
    "home_notify": False, "home_record": False,
    "away_notify": True, "away_record": True,
    "night_notify": True, "night_record": True,
}

# Settings screen layout: section -> option keys, in display order.
OPTION_SECTIONS = {
    "storage": [CONF_FOLDER, CONF_MAX_TOTAL_MIN, CONF_MAX_AGE_H],
    "motion": [CONF_SENSITIVITY, CONF_IGNORE_AREAS, CONF_MOTION_FPS, CONF_KEYFRAMES_ONLY],
    "clips": [CONF_PRE_ROLL, CONF_POST_ROLL, CONF_MAX_CLIP, CONF_AUDIO],
    "notifications": [CONF_NOTIFY_ENABLED, CONF_NOTIFY_SERVICE, CONF_NOTIFY_ON,
                      CONF_NOTIFY_COOLDOWN, CONF_NOTIFY_ACTIONS],
    "modes": [CONF_MODE_PRESENCE, CONF_NIGHT_START, CONF_NIGHT_END,
              "home_notify", "home_record", "away_notify", "away_record",
              "night_notify", "night_record"],
    "logging": [CONF_EVENTLOG_ENABLED, CONF_EVENTLOG_FOLDER, CONF_EVENTLOG_KEEP_DAYS],
}

# Options applied on the fly. Changing any other option reloads the integration.
LIVE_OPTIONS = {
    CONF_SENSITIVITY, CONF_MOTION_FPS, CONF_PRE_ROLL, CONF_POST_ROLL, CONF_MAX_CLIP,
    CONF_MAX_TOTAL_MIN, CONF_MAX_AGE_H, CONF_AUDIO, CONF_IGNORE_AREAS,
    CONF_NOTIFY_ENABLED, CONF_NOTIFY_SERVICE, CONF_NOTIFY_ON,
    CONF_NOTIFY_COOLDOWN, CONF_NOTIFY_ACTIONS, CONF_NOTIFY_PAUSED_UNTIL,
    CONF_MODE, CONF_MODE_PRESENCE, CONF_NIGHT_START, CONF_NIGHT_END,
    *(f"{m}_{k}" for m in ("home", "away", "night") for k in ("notify", "record")),
    CONF_EVENTLOG_ENABLED, CONF_EVENTLOG_FOLDER, CONF_EVENTLOG_KEEP_DAYS,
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

PLATFORMS = ["camera", "binary_sensor", "sensor", "switch", "button", "event", "number", "image", "select"]
