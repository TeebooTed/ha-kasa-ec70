"""The blueprints in this repo load, and fill in to valid automations."""

from pathlib import Path

import pytest
from homeassistant.components.blueprint.models import Blueprint
from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.helpers import config_validation as cv
from homeassistant.util.yaml import load_yaml

FOLDER = Path(__file__).parent.parent / "blueprints" / "automation" / "TeebooTed"

SAMPLE_INPUTS = {
    "camera_entity": "camera.kasa_ec70_porch",
    "notify_device": "0123456789abcdef0123456789abcdef",
    "leader": "select.backyard_mode",
    "followers": ["select.kasa_ec70_porch_mode"],
}

FILES = sorted(FOLDER.glob("*.yaml"))


def test_blueprints_exist():
    assert FILES


@pytest.mark.parametrize("path", FILES, ids=[p.name for p in FILES])
def test_blueprint(path):
    blueprint = Blueprint(load_yaml(path), expected_domain="automation",
                          schema=BLUEPRINT_SCHEMA)
    assert blueprint.metadata["source_url"].endswith(path.name)
    inputs = {k: v for k, v in SAMPLE_INPUTS.items() if k in blueprint.inputs}
    missing = [k for k, v in blueprint.inputs.items()
               if k not in inputs and not (isinstance(v, dict) and "default" in v)]
    assert not missing, f"no sample value for {missing}"
    from homeassistant.components.blueprint.models import BlueprintInputs
    config = BlueprintInputs(blueprint, {"use_blueprint": {
        "path": path.name, "input": inputs}}).async_substitute()
    cv.TRIGGER_SCHEMA(config["triggers"])
    cv.SCRIPT_SCHEMA(config["actions"])
    if "conditions" in config:
        for condition in config["conditions"]:
            cv.CONDITION_SCHEMA(condition)


def test_dashboard_examples_parse():
    folder = Path(__file__).parent.parent / "dashboards"
    files = sorted(folder.glob("*.yaml"))
    assert files
    for path in files:
        card = load_yaml(path)
        assert card["type"] == "vertical-stack" and card["cards"]
