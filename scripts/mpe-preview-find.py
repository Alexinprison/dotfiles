"""Toggle the tested MPE 0.8.42 preview workaround in the WSL extension host."""

import argparse
import hashlib
import stat
import tempfile
from pathlib import Path


EXTENSION = "shd101wyy.markdown-preview-enhanced-0.8.42"
BUNDLE = Path.home() / ".vscode-server/extensions" / EXTENSION / "out/native/extension.js"
BACKUP = Path.home() / ".local/state/vscode-extension-backups" / (EXTENSION + ".extension.js.bak")
ORIGINAL = "452b580a99fda866c1c85264622760e548c94e5f7ed8c6a253df750b954e3644"
PATCHED = "6a268e716e67f6c8f6b9893248b26be6c0dc801dd2ae6de68b19d27935b11ae2"
# Restrict the edit to the regular preview, leaving the custom editor alone.
PREVIEW = b'createWebviewPanel("markdown-preview-enhanced",this.getPreviewTabTitle(t),i,{enableFindWidget:!0'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "apply", "restore"))
    action = parser.parse_args().action
    if not BUNDLE.is_file() or BUNDLE.is_symlink():
        raise SystemExit(f"Expected the WSL extension file at {BUNDLE}")
    current = BUNDLE.read_bytes()
    state = {ORIGINAL: "original", PATCHED: "patched"}.get(digest(current))
    if not state:
        raise SystemExit("Unknown MPE bundle. No changes made.")
    print(f"{BUNDLE} ({state})")
    if action == "check":
        return
    if (action, state) in {("apply", "patched"), ("restore", "original")}:
        return

    if action == "apply":
        updated = current.replace(PREVIEW, PREVIEW.replace(b"!0", b"!1"), 1)
        if digest(updated) != PATCHED:
            raise SystemExit("Unexpected preview code. No changes made.")
        BACKUP.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not BACKUP.exists():
            with BACKUP.open("xb") as stream:
                stream.write(current)
    original = BACKUP.read_bytes() if BACKUP.is_file() else None
    if not original or digest(original) != ORIGINAL:
        raise SystemExit(f"Missing or invalid backup at {BACKUP}")
    if action == "restore":
        updated = original

    with tempfile.TemporaryDirectory(dir=BUNDLE.parent) as directory:
        temp = Path(directory) / BUNDLE.name
        temp.write_bytes(updated)
        temp.chmod(stat.S_IMODE(BUNDLE.stat().st_mode))
        if BUNDLE.read_bytes() != current:
            raise SystemExit("MPE changed during the operation. Please check the installed version.")
        temp.replace(BUNDLE)
    print("Run 'Developer: Reload Window' in VS Code.")


if __name__ == "__main__":
    main()
