"""Tkinter GUI for building, saving, and flashing keypad YAML configs.

The editor works entirely in terms of the same YAML documents the CLI flashes,
so anything built here can also be flashed later with ``vaydeer-flash flash``.
Pure helpers live at module level (and are unit tested); tkinter is imported
only when the app actually runs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .config import LayerConfig, parse_config
from .errors import ConfigError
from .hid_device import SUPPORTED_KEY_COUNT, SUPPORTED_KEY_COUNTS
from .keycodes import resolve_key_sequence

# Physical layouts: 1-key, 4-key (2x2), 6-key (2 rows of 3), 9-key (3x3).
KEY_GRID_COLUMNS: dict[int, int] = {1: 1, 4: 2, 6: 3, 9: 3}

EMPTY_KEY_WORDS = {"", "none", "empty", "disabled"}

MODIFIER_TOKENS = ("CTRL", "SHIFT", "ALT", "WIN")

# Tk keysym -> YAML key token, used by the "capture a shortcut" feature.
TK_KEYSYM_TOKENS: dict[str, str] = {
    "Return": "ENTER",
    "KP_Enter": "NUM_ENTER",
    "Escape": "ESC",
    "space": "SPACE",
    "Tab": "TAB",
    "BackSpace": "BACKSPACE",
    "Delete": "DELETE",
    "Insert": "INSERT",
    "Home": "HOME",
    "End": "END",
    "Prior": "PAGE_UP",
    "Next": "PAGE_DOWN",
    "Left": "LEFT",
    "Right": "RIGHT",
    "Up": "UP",
    "Down": "DOWN",
    "Caps_Lock": "CAPS_LOCK",
    "Num_Lock": "NUM_LOCK",
    "Scroll_Lock": "SCROLL_LOCK",
    "Print": "PRINT_SCREEN",
    "Pause": "PAUSE",
    "semicolon": ";",
    "equal": "=",
    "comma": ",",
    "minus": "-",
    "period": ".",
    "slash": "/",
    "grave": "BACKTICK",
    "bracketleft": "[",
    "backslash": "BACKSLASH",
    "bracketright": "]",
    "apostrophe": "'",
    "Shift_L": "SHIFT",
    "Shift_R": "SHIFT",
    "Control_L": "CTRL",
    "Control_R": "CTRL",
    "Alt_L": "ALT",
    "Alt_R": "ALT",
    "Option_L": "ALT",
    "Option_R": "ALT",
    "Meta_L": "WIN",
    "Meta_R": "WIN",
    "Super_L": "WIN",
    "Super_R": "WIN",
    "Win_L": "WIN",
    "Win_R": "WIN",
    "Command": "WIN",
    "Menu": "MENU",
}
TK_KEYSYM_TOKENS.update({chr(code): chr(code).upper() for code in range(ord("a"), ord("z") + 1)})
TK_KEYSYM_TOKENS.update({chr(code): chr(code) for code in range(ord("A"), ord("Z") + 1)})
TK_KEYSYM_TOKENS.update({str(digit): str(digit) for digit in range(10)})
TK_KEYSYM_TOKENS.update({f"F{number}": f"F{number}" for number in range(1, 25)})


@dataclass
class KeyEntry:
    """One editable key slot: a display name plus a 'CTRL+C'-style key text."""

    position: int
    name: str = ""
    keys_text: str = ""


def validate_keys_text(text: str) -> tuple[int, ...]:
    """Resolve an editor key string to key codes; empty markers resolve to ()."""

    stripped = text.strip()
    if stripped.lower() in EMPTY_KEY_WORDS:
        return ()
    return tuple(resolve_key_sequence(stripped))


def entries_to_config_dict(name: str, key_count: int, entries: list[KeyEntry]) -> dict[str, Any]:
    """Build a YAML-ready config mapping from editor entries.

    Unassigned keys are omitted, matching the example configs. Entries whose
    display name just repeats the key text collapse to the scalar form.
    """

    if key_count not in SUPPORTED_KEY_COUNTS:
        supported = ", ".join(str(count) for count in sorted(SUPPORTED_KEY_COUNTS))
        raise ConfigError(f"key_count={key_count}, supported counts are: {supported}")

    keys: dict[int, Any] = {}
    for entry in sorted(entries, key=lambda item: item.position):
        try:
            key_codes = validate_keys_text(entry.keys_text)
        except ConfigError as exc:
            raise ConfigError(f"Key {entry.position}: {exc}") from exc
        if not key_codes:
            continue
        keys_value = entry.keys_text.strip()
        display_name = entry.name.strip()
        if display_name and display_name != keys_value:
            keys[entry.position] = {"name": display_name, "keys": keys_value}
        else:
            keys[entry.position] = keys_value

    return {
        "key_count": key_count,
        "layer": {"name": name.strip() or "Custom", "keys": keys},
    }


def entries_to_layer_config(name: str, key_count: int, entries: list[KeyEntry]) -> LayerConfig:
    return parse_config(entries_to_config_dict(name, key_count, entries), expected_keys=key_count)


def config_dict_to_yaml(config: dict[str, Any]) -> str:
    return yaml.safe_dump(config, sort_keys=False, default_flow_style=False, allow_unicode=True)


def keys_value_to_text(value: Any) -> str:
    if isinstance(value, list):
        return "+".join(str(item) for item in value)
    if value is None:
        return ""
    return str(value)


def editable_assignment(value: Any) -> tuple[str, str]:
    """Convert a raw YAML key assignment into editable (name, keys_text)."""

    if value is None or value == []:
        return "", ""
    if isinstance(value, str) and value.strip().lower() in EMPTY_KEY_WORDS:
        return "", ""
    if isinstance(value, dict):
        if value.get("empty") is True:
            return "", ""
        key_value = value.get("keys", value.get("key", value.get("raw")))
        return str(value.get("name") or ""), keys_value_to_text(key_value)
    return "", keys_value_to_text(value)


@dataclass
class EditableConfig:
    name: str
    key_count: int
    entries: list[KeyEntry] = field(default_factory=list)


def load_editable_config(path: Path) -> EditableConfig:
    """Load a YAML config preserving the human-readable key text for editing."""

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"Unable to read config {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc

    layer = parse_config(raw)
    entries = {position: KeyEntry(position) for position in range(1, layer.key_count + 1)}
    for raw_position, raw_value in raw["layer"].get("keys", {}).items():
        position = int(raw_position)
        name, keys_text = editable_assignment(raw_value)
        entries[position] = KeyEntry(position, name, keys_text)
    return EditableConfig(
        name=layer.name,
        key_count=layer.key_count,
        entries=[entries[position] for position in sorted(entries)],
    )


def keysym_to_token(keysym: str) -> str | None:
    return TK_KEYSYM_TOKENS.get(keysym)


def combo_text(held_modifiers: list[str], token: str) -> str:
    ordered = [modifier for modifier in MODIFIER_TOKENS if modifier in held_modifiers]
    return "+".join([*ordered, token])


def run_app() -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("Vaydeer Config Editor")
    root.minsize(560, 420)

    name_var = tk.StringVar(value="Custom")
    key_count_var = tk.StringVar(value=str(SUPPORTED_KEY_COUNT))
    status_var = tk.StringVar(value="Build a layout, then save it as YAML or flash it.")

    rows: list[dict[str, Any]] = []
    capture_state: dict[str, Any] = {"row": None, "modifiers": []}

    def set_status(message: str) -> None:
        status_var.set(message)

    def current_entries() -> list[KeyEntry]:
        return [
            KeyEntry(
                position=index + 1,
                name=row["name_var"].get(),
                keys_text=row["keys_var"].get(),
            )
            for index, row in enumerate(rows)
        ]

    def build_layer_config() -> LayerConfig | None:
        try:
            return entries_to_layer_config(
                name_var.get(), int(key_count_var.get()), current_entries()
            )
        except ConfigError as exc:
            messagebox.showerror("Invalid config", str(exc), parent=root)
            return None

    def stop_capture(message: str | None = None) -> None:
        row = capture_state["row"]
        capture_state["row"] = None
        capture_state["modifiers"] = []
        if row is not None:
            row["capture_button"].configure(text="Capture")
        if message:
            set_status(message)

    def start_capture(row: dict[str, Any]) -> None:
        if capture_state["row"] is row:
            stop_capture("Capture cancelled.")
            return
        stop_capture()
        capture_state["row"] = row
        row["capture_button"].configure(text="Press...")
        set_status(
            f"Key {row['position']}: press a shortcut (modifiers first). "
            "Click Capture again to cancel."
        )

    def on_key_press(event: Any) -> str | None:
        row = capture_state["row"]
        if row is None:
            return None
        token = keysym_to_token(str(event.keysym))
        if token is None:
            set_status(f"Unrecognized key {event.keysym!r}; type it manually instead.")
            return "break"
        if token in MODIFIER_TOKENS:
            if token not in capture_state["modifiers"]:
                capture_state["modifiers"].append(token)
            return "break"
        text = combo_text(capture_state["modifiers"], token)
        row["keys_var"].set(text)
        stop_capture(f"Key {row['position']} set to {text}.")
        return "break"

    def on_key_release(event: Any) -> str | None:
        if capture_state["row"] is None:
            return None
        token = keysym_to_token(str(event.keysym))
        if token in capture_state["modifiers"]:
            capture_state["modifiers"].remove(token)
        return "break"

    root.bind("<KeyPress>", on_key_press)
    root.bind("<KeyRelease>", on_key_release)

    toolbar = ttk.Frame(root, padding=(12, 12, 12, 4))
    toolbar.pack(fill="x")

    ttk.Label(toolbar, text="Layer name:").pack(side="left")
    name_entry = ttk.Entry(toolbar, textvariable=name_var, width=18)
    name_entry.pack(side="left", padx=(4, 12))

    ttk.Label(toolbar, text="Keys:").pack(side="left")
    key_count_box = ttk.Combobox(
        toolbar,
        textvariable=key_count_var,
        values=[str(count) for count in sorted(SUPPORTED_KEY_COUNTS)],
        width=4,
        state="readonly",
    )
    key_count_box.pack(side="left", padx=(4, 12))

    grid_frame = ttk.Frame(root, padding=(12, 4))
    grid_frame.pack(fill="both", expand=True)

    def rebuild_grid(entries: list[KeyEntry] | None = None) -> None:
        stop_capture()
        previous = entries if entries is not None else current_entries()
        for child in grid_frame.winfo_children():
            child.destroy()
        rows.clear()

        key_count = int(key_count_var.get())
        columns = KEY_GRID_COLUMNS[key_count]
        for column in range(columns):
            grid_frame.columnconfigure(column, weight=1)

        for index in range(key_count):
            position = index + 1
            old = previous[index] if index < len(previous) else KeyEntry(position)
            cell = ttk.LabelFrame(grid_frame, text=f"Key {position}", padding=8)
            cell.grid(
                row=index // columns,
                column=index % columns,
                padx=4,
                pady=4,
                sticky="nsew",
            )
            cell.columnconfigure(1, weight=1)

            name_var_row = tk.StringVar(value=old.name)
            keys_var_row = tk.StringVar(value=old.keys_text)

            ttk.Label(cell, text="Name").grid(row=0, column=0, sticky="w")
            ttk.Entry(cell, textvariable=name_var_row).grid(
                row=0, column=1, columnspan=2, sticky="ew", padx=(6, 0)
            )
            ttk.Label(cell, text="Keys").grid(row=1, column=0, sticky="w", pady=(4, 0))
            ttk.Entry(cell, textvariable=keys_var_row).grid(
                row=1, column=1, sticky="ew", padx=(6, 4), pady=(4, 0)
            )
            row: dict[str, Any] = {
                "position": position,
                "name_var": name_var_row,
                "keys_var": keys_var_row,
            }
            capture_button = ttk.Button(
                cell, text="Capture", width=8, command=lambda r=row: start_capture(r)
            )
            capture_button.grid(row=1, column=2, pady=(4, 0))
            row["capture_button"] = capture_button
            rows.append(row)

    key_count_box.bind("<<ComboboxSelected>>", lambda _event: rebuild_grid())

    def do_new() -> None:
        name_var.set("Custom")
        rebuild_grid(entries=[])
        set_status("Started a new empty layout.")

    def do_load() -> None:
        path = filedialog.askopenfilename(
            parent=root,
            title="Load config",
            filetypes=[("YAML configs", "*.yaml *.yml"), ("All files", "*")],
        )
        if not path:
            return
        try:
            loaded = load_editable_config(Path(path))
        except ConfigError as exc:
            messagebox.showerror("Load failed", str(exc), parent=root)
            return
        name_var.set(loaded.name)
        key_count_var.set(str(loaded.key_count))
        rebuild_grid(entries=loaded.entries)
        set_status(f"Loaded {path}.")

    def do_save() -> None:
        if build_layer_config() is None:
            return
        path = filedialog.asksaveasfilename(
            parent=root,
            title="Save config",
            defaultextension=".yaml",
            filetypes=[("YAML configs", "*.yaml *.yml"), ("All files", "*")],
        )
        if not path:
            return
        config = entries_to_config_dict(
            name_var.get(), int(key_count_var.get()), current_entries()
        )
        Path(path).write_text(config_dict_to_yaml(config), encoding="utf-8")
        set_status(f"Saved {path}.")

    def do_preview() -> None:
        if build_layer_config() is None:
            return
        config = entries_to_config_dict(
            name_var.get(), int(key_count_var.get()), current_entries()
        )
        preview = tk.Toplevel(root)
        preview.title("YAML Preview")
        text = tk.Text(preview, width=48, height=24, font=("Consolas", 11))
        text.insert("1.0", config_dict_to_yaml(config))
        text.configure(state="disabled")
        text.pack(fill="both", expand=True, padx=8, pady=8)

    def flash_worker(config: LayerConfig, dry_run: bool) -> None:
        from .errors import VaydeerError
        from .flasher import flash_config

        try:
            result = flash_config(config, dry_run=dry_run)
        except VaydeerError as exc:
            error_text = str(exc)
            root.after(0, lambda: flash_done(error=error_text))
            return
        if dry_run:
            message = f"Dry run built {len(result.frames)} frames for layer {config.name!r}."
        else:
            message = (
                f"Flashed {config.key_count}-key layer {config.name!r} "
                f"(device firmware {result.device_info.version_string})."
            )
        root.after(0, lambda: flash_done(message=message))

    def flash_done(message: str | None = None, error: str | None = None) -> None:
        for button in action_buttons:
            button.configure(state="normal")
        if error is not None:
            set_status("Flash failed.")
            messagebox.showerror("Flash failed", error, parent=root)
        elif message is not None:
            set_status(message)

    def do_flash(dry_run: bool) -> None:
        config = build_layer_config()
        if config is None:
            return
        if not any(not assignment.is_empty for assignment in config.assignments):
            messagebox.showerror("Invalid config", "Assign at least one key first.", parent=root)
            return
        if not dry_run and not messagebox.askyesno(
            "Flash keypad",
            f"Write layer {config.name!r} to the connected {config.key_count}-key keypad?",
            parent=root,
        ):
            return
        for button in action_buttons:
            button.configure(state="disabled")
        set_status("Dry run..." if dry_run else "Flashing...")
        import threading

        threading.Thread(target=flash_worker, args=(config, dry_run), daemon=True).start()

    action_buttons: list[Any] = []
    for label, command in (
        ("New", do_new),
        ("Load...", do_load),
        ("Save...", do_save),
        ("Preview", do_preview),
        ("Dry Run", lambda: do_flash(dry_run=True)),
        ("Flash", lambda: do_flash(dry_run=False)),
    ):
        button = ttk.Button(toolbar, text=label, command=command)
        button.pack(side="left", padx=2)
        action_buttons.append(button)

    footer = ttk.Frame(root, padding=(12, 4, 12, 12))
    footer.pack(fill="x", side="bottom")
    ttk.Label(footer, textvariable=status_var).pack(anchor="w")
    ttk.Label(
        footer,
        text=(
            "Keys use YAML names from SUPPORTED_KEYS.md, e.g. CTRL+C or F13. "
            "On macOS the keypad's WIN is Command (\N{PLACE OF INTEREST SIGN}) "
            "and ALT is Option (\N{OPTION KEY})."
        ),
        foreground="gray",
    ).pack(anchor="w")

    rebuild_grid(entries=[])
    root.mainloop()


def main() -> None:
    run_app()


if __name__ == "__main__":
    main()
