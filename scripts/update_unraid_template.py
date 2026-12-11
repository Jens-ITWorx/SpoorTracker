#!/usr/bin/env python3
"""Safely update a DockerMan template value without exposing it in argv."""
from __future__ import annotations

import os
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path


def _validate_xml_text(value: str) -> None:
    invalid = [
        char
        for char in value
        if not (
            char in "\t\n\r"
            or "\u0020" <= char <= "\ud7ff"
            or "\ue000" <= char <= "\ufffd"
        )
    ]
    if invalid:
        raise ValueError("Template value contains characters forbidden by XML 1.0")


def _write_tree(path: Path, tree: ET.ElementTree) -> None:
    handle, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(handle)
    temporary = Path(temporary_name)
    try:
        tree.write(temporary, encoding="utf-8", xml_declaration=True)
        # DockerMan templates contain the injected runtime secrets in plaintext.
        # Mask=true only controls their presentation in the UI.
        temporary.chmod(0o600)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def update_config(path: Path, target: str, value: str, *, update_default: bool = False) -> None:
    path = path.resolve(strict=True)
    if not target:
        raise ValueError("Config target must not be empty")
    _validate_xml_text(value)

    tree = ET.parse(path)
    matches = [node for node in tree.getroot().iter("Config") if node.get("Target") == target]
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one Config with Target={target!r}; found {len(matches)}")
    matches[0].text = value
    if update_default:
        matches[0].set("Default", value)
    _write_tree(path, tree)


def update_element(path: Path, tag: str, value: str) -> None:
    path = path.resolve(strict=True)
    if not tag:
        raise ValueError("Element tag must not be empty")
    _validate_xml_text(value)

    tree = ET.parse(path)
    matches = tree.getroot().findall(tag)
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one direct child element {tag!r}; found {len(matches)}")
    matches[0].text = value
    _write_tree(path, tree)


def main(argv: list[str]) -> int:
    value = os.environ.get("SPOORTRACK_TEMPLATE_VALUE", "")
    if len(argv) == 3:
        update_config(Path(argv[1]), argv[2], value)
    elif len(argv) == 4 and argv[2] == "--config-default":
        update_config(Path(argv[1]), argv[3], value, update_default=True)
    elif len(argv) == 4 and argv[2] == "--element":
        update_element(Path(argv[1]), argv[3], value)
    else:
        print(
            "usage: update_unraid_template.py TEMPLATE_PATH [--config-default|--element] SELECTOR",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
