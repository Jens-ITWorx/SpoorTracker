from __future__ import annotations

import importlib.util
import os
import stat
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest


HELPER_PATH = Path(__file__).resolve().parents[3] / "scripts" / "update_unraid_template.py"
SPEC = importlib.util.spec_from_file_location("update_unraid_template", HELPER_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_update_config_round_trips_xml_metacharacters(tmp_path):
    template = tmp_path / "template.xml"
    template.write_text(
        '<?xml version="1.0"?><Container><Config Target="SECRET">old</Config></Container>',
        encoding="utf-8",
    )
    value = "strong&<secret>\"'\\path\nsecond line"

    MODULE.update_config(template, "SECRET", value)

    parsed = ET.parse(template)
    assert parsed.getroot().find("Config").text == value
    if os.name != "nt":
        assert stat.S_IMODE(template.stat().st_mode) == 0o600


def test_update_config_fails_closed_for_missing_or_invalid_targets(tmp_path):
    template = tmp_path / "template.xml"
    template.write_text('<Container><Config Target="SECRET"/></Container>', encoding="utf-8")

    with pytest.raises(ValueError, match="exactly one Config"):
        MODULE.update_config(template, "UNKNOWN", "value")
    with pytest.raises(ValueError, match="forbidden by XML"):
        MODULE.update_config(template, "SECRET", "value\x00")


def test_update_element_and_config_default_keep_template_in_sync(tmp_path):
    template = tmp_path / "template.xml"
    template.write_text(
        '<Container><Name>old</Name><Config Target="80" Default="1201">1201</Config></Container>',
        encoding="utf-8",
    )

    MODULE.update_element(template, "Name", "spoortracker-review")
    MODULE.update_config(template, "80", "41201", update_default=True)

    root = ET.parse(template).getroot()
    assert root.findtext("Name") == "spoortracker-review"
    port = root.find("Config")
    assert port is not None
    assert port.text == "41201"
    assert port.get("Default") == "41201"
