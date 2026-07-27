"""Tests for the pure helpers behind the config editor GUI."""

from pathlib import Path

import pytest
import yaml

from vaydeer_keypad.config import parse_config
from vaydeer_keypad.config_editor import (
    KeyEntry,
    combo_text,
    config_dict_to_yaml,
    editable_assignment,
    entries_to_config_dict,
    entries_to_layer_config,
    keysym_to_token,
    load_editable_config,
    validate_keys_text,
)
from vaydeer_keypad.errors import ConfigError


def test_validate_keys_text_resolves_combos() -> None:
    assert validate_keys_text("CTRL+C") == (17, 67)
    assert validate_keys_text("f13") == (124,)


@pytest.mark.parametrize("text", ["", "  ", "none", "Empty", "disabled"])
def test_validate_keys_text_empty_markers(text: str) -> None:
    assert validate_keys_text(text) == ()


def test_validate_keys_text_rejects_unknown() -> None:
    with pytest.raises(ConfigError):
        validate_keys_text("NOT_A_KEY")


def test_entries_to_config_dict_shapes() -> None:
    entries = [
        KeyEntry(1, "Copy", "CTRL+C"),
        KeyEntry(2, "", "A"),
        KeyEntry(3, "B", "B"),
        KeyEntry(4, "Ignored", ""),
    ]
    config = entries_to_config_dict("Claude", 9, entries)
    assert config["key_count"] == 9
    assert config["layer"]["name"] == "Claude"
    assert config["layer"]["keys"] == {
        1: {"name": "Copy", "keys": "CTRL+C"},
        2: "A",
        3: "B",
    }


def test_entries_to_config_dict_reports_position() -> None:
    with pytest.raises(ConfigError, match="Key 5"):
        entries_to_config_dict("X", 9, [KeyEntry(5, "", "BOGUS")])


def test_entries_to_config_dict_rejects_bad_key_count() -> None:
    with pytest.raises(ConfigError, match="supported counts"):
        entries_to_config_dict("X", 5, [])


def test_entries_roundtrip_through_yaml() -> None:
    entries = [KeyEntry(1, "Copy", "CTRL+C"), KeyEntry(9, "", "SPACE")]
    config = entries_to_config_dict("Round", 9, entries)
    reparsed = parse_config(yaml.safe_load(config_dict_to_yaml(config)))
    assert reparsed.name == "Round"
    assert reparsed.assignment_for_position(1).name == "Copy"
    assert reparsed.assignment_for_position(1).key_codes == (17, 67)
    assert reparsed.assignment_for_position(9).key_codes == (32,)
    assert reparsed.assignment_for_position(5).is_empty


def test_entries_to_layer_config_validates() -> None:
    layer = entries_to_layer_config("L", 4, [KeyEntry(2, "", "ESC")])
    assert layer.key_count == 4
    assert layer.assignment_for_position(2).key_codes == (27,)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ("", "")),
        ("none", ("", "")),
        ({"empty": True}, ("", "")),
        ("CTRL+C", ("", "CTRL+C")),
        (65, ("", "65")),
        (["CTRL", "C"], ("", "CTRL+C")),
        ({"name": "Copy", "keys": "CTRL+C"}, ("Copy", "CTRL+C")),
        ({"key": "A"}, ("", "A")),
        ({"name": "Raw", "raw": [17, 67]}, ("Raw", "17+67")),
    ],
)
def test_editable_assignment(value: object, expected: tuple[str, str]) -> None:
    assert editable_assignment(value) == expected


def test_load_editable_config(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "key_count: 4\n"
        "layer:\n"
        "  name: Test\n"
        "  keys:\n"
        "    1:\n"
        "      name: Copy\n"
        "      keys: CTRL+C\n"
        "    3: F13\n",
        encoding="utf-8",
    )
    loaded = load_editable_config(path)
    assert loaded.name == "Test"
    assert loaded.key_count == 4
    assert [entry.position for entry in loaded.entries] == [1, 2, 3, 4]
    assert loaded.entries[0] == KeyEntry(1, "Copy", "CTRL+C")
    assert loaded.entries[1] == KeyEntry(2, "", "")
    assert loaded.entries[2] == KeyEntry(3, "", "F13")


def test_load_editable_config_rejects_invalid(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("key_count: 9\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_editable_config(path)


def test_example_claude_mac_config_is_editable_and_valid() -> None:
    path = Path(__file__).parent.parent / "examples" / "9key-claude-mac.yaml"
    loaded = load_editable_config(path)
    assert loaded.key_count == 9
    entries_to_layer_config(loaded.name, loaded.key_count, loaded.entries)


@pytest.mark.parametrize(
    ("keysym", "token"),
    [
        ("a", "A"),
        ("A", "A"),
        ("7", "7"),
        ("F13", "F13"),
        ("Return", "ENTER"),
        ("Meta_L", "WIN"),
        ("Command", "WIN"),
        ("Option_R", "ALT"),
        ("comma", ","),
        ("Unknown_Key", None),
    ],
)
def test_keysym_to_token(keysym: str, token: str | None) -> None:
    assert keysym_to_token(keysym) == token


def test_combo_text_orders_and_dedupes_modifiers() -> None:
    assert combo_text(["SHIFT", "CTRL", "SHIFT"], "P") == "CTRL+SHIFT+P"
    assert combo_text([], "ESC") == "ESC"


def test_captured_combos_resolve() -> None:
    text = combo_text(["WIN"], "N")
    assert validate_keys_text(text) == (91, 78)
