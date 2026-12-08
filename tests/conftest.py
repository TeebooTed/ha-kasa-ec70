"""Shared test fixtures."""

import pytest

from .fake_camera import FakeCamera

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
async def camera(socket_enabled):
    cam = FakeCamera(speed=10)
    await cam.start()
    yield cam
    await cam.stop()


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "media" / "kasa_ec70"
