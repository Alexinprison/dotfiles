"""Toggle the Markdown Preview Enhanced split-preview find widget in WSL."""

import argparse
import json
import os
import re
import stat
import tempfile
from pathlib import Path


def installations():
    """Prefer VS Code's index to stale directories left behind after upgrades."""
    server = os.environ.get("VSCODE_AGENT_FOLDER") or Path.home() / ".vscode-server"
    root = Path(server) / "extensions"
    index = root / "extensions.json"
    if not index.exists():
        return root.glob("*/package.json")

    manifests = set()
    for entry in json.loads(index.read_bytes()):
        location = entry.get("location", {})
        folder = entry.get("relativeLocation") or location.get("fsPath") or location.get("path")
        if folder:
            manifests.add(root / folder / "package.json")
    return sorted(manifests)


def locate(directory):
    manifests = [directory / "package.json"] if directory else installations()
    matches = []
    for path in manifests:
        if not path.is_file():
            continue
        try:
            package = json.loads(path.read_bytes())
        except (OSError, ValueError):
            if directory:
                raise
            continue
        contributes = package.get("contributes") or {}
        commands = {
            c.get("command") for c in contributes.get("commands", []) if isinstance(c, dict)
        }
        # Identify the preview by its public commands, independent of folder and publisher.
        for editor in contributes.get("customEditors", []):
            view = editor["viewType"]
            if {f"{view}.openPreviewToTheSide", f"{view}.runAllCodeChunks"} <= commands:
                matches.append((path.parent, package, view))

    if not matches:
        raise SystemExit("MPE not found. Check the WSL installation or pass --extension-dir PATH.")
    if len(matches) > 1:
        paths = "\n".join(str(m[0]) for m in matches)
        raise SystemExit(f"Multiple MPE installations. Select one with --extension-dir PATH.\n{paths}")

    folder, package, view = matches[0]
    bundle = folder / package["main"]
    if (not bundle.is_file() or bundle.is_symlink()
            or folder.resolve() not in bundle.resolve().parents):
        raise SystemExit(f"Invalid extension entry point at {bundle}")
    # Keep the original backup naming convention, including the installed version.
    name = "{publisher}.{name}-{version}.extension.js.bak".format_map(package)
    if Path(name).name != name:
        raise SystemExit("Invalid extension metadata.")
    backup = Path.home() / ".local/state/vscode-extension-backups" / name
    return bundle, backup, view


def preview_options(data, view):
    """Locate the fourth argument of the single split preview creation call."""
    call = rb"""\bcreateWebviewPanel\s*\(\s*(['"])""" + re.escape(view.encode()) + rb"""\1\s*,"""
    calls = list(re.finditer(call, data))
    if len(calls) != 1:
        raise SystemExit(f"Expected one split preview, found {len(calls)}. No changes made.")

    # Skip the title and column arguments. Do not scan into a subsequent call
    # if a new build moves the options out of this inline object.
    start = calls[0].end()
    depth = commas = 0
    for token in re.compile(rb"[(),;{}]").finditer(data, start):
        if token[0] == b"(":
            depth += 1
        elif token[0] == b")" and depth:
            depth -= 1
        elif token[0] != b",":
            break
        elif not depth:
            commas += 1
            if commas == 2:
                options = re.compile(rb"\s*\{([^{};]*)\}\s*,?\s*\)").match(data, token.end())
                if options:
                    return options[1], options.start(1)
                break
    raise SystemExit("Unrecognized preview options. No changes made.")


def preview_variants(data, view):
    """Return the enabled and disabled bundles, preserving all other bytes."""
    options, offset = preview_options(data, view)
    widget = rb"""(?:^|,)\s*['"]?enableFindWidget['"]?\s*:\s*(!0|!1|true|false)(?=\s*(?:,|$))"""
    match = re.search(widget, options)
    if not match or options.count(b"enableFindWidget") != 1:
        raise SystemExit("Expected one boolean preview find option. No changes made.")

    enabled, disabled = (b"!0", b"!1") if match[1].startswith(b"!") else (b"true", b"false")
    start = offset + match.start(1)
    end = offset + match.end(1)
    alternate = disabled if match[1] == enabled else enabled
    changed = data[:start] + alternate + data[end:]
    return (data, changed) if match[1] == enabled else (changed, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "apply", "restore"))
    parser.add_argument("--extension-dir", type=Path, help="MPE installation containing package.json")
    args = parser.parse_args()
    bundle, backup, view = locate(args.extension_dir)
    current = bundle.read_bytes()
    original, patched = preview_variants(current, view)
    state = "original" if current == original else "patched"
    print(f"{bundle} ({state})")
    if args.action == "check":
        return
    updated = patched if args.action == "apply" else original
    if current == updated:
        return

    if args.action == "apply" and not backup.exists():
        backup.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with backup.open("xb") as stream:
            stream.write(original)
    # Compare every byte except the verified option before overwriting an installation.
    if backup.is_symlink() or not backup.is_file() or backup.read_bytes() != original:
        raise SystemExit(f"Missing or mismatched backup at {backup}. Extension unchanged.")

    with tempfile.TemporaryDirectory(dir=bundle.parent) as directory:
        temp = Path(directory) / bundle.name
        temp.write_bytes(updated)
        temp.chmod(stat.S_IMODE(bundle.stat().st_mode))
        if bundle.read_bytes() != current:
            raise SystemExit("MPE changed during the operation. Please check the installed version.")
        temp.replace(bundle)
    print("Run 'Developer: Reload Window' in VS Code.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"Cannot process MPE installation: {error}") from error
