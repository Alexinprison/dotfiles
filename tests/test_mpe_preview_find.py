"""Exercise the command-line tool in a temporary WSL home."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/mpe-preview-find.py"
PREVIEW = (
    b'window.createWebviewPanel("reader",this.getPreviewTabTitle(t,!1,!!(A&&wG())),i,'
    b'{enableFindWidget:!0,localResourceRoots:f,enableScripts:!0,retainContextWhenHidden:!0})'
)
CUSTOM = b'const other={webviewOptions:{enableFindWidget:!0,retainContextWhenHidden:!0}};'
PATCHED = PREVIEW.replace(b"enableFindWidget:!0", b"enableFindWidget:!1")


class PreviewFindTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / ".vscode-server/extensions"
        self.backups = self.home / ".local/state/vscode-extension-backups"

    def install(self, folder, version, data=PREVIEW):
        package = {
            "publisher": "example",
            "name": "renamed",
            "version": version,
            "main": "./dist/main.js",
            "contributes": {
                "customEditors": [{"viewType": "reader"}],
                "commands": [
                    {"command": "reader.openPreviewToTheSide"},
                    {"command": "reader.runAllCodeChunks"},
                ],
            },
        }
        path = self.root / folder
        bundle = path / package["main"]
        bundle.parent.mkdir(parents=True)
        (path / "package.json").write_text(json.dumps(package))
        bundle.write_bytes(data)
        return bundle

    def cli(self, *args, success=True):
        result = subprocess.run(
            [sys.executable, SCRIPT, *args],
            env={**os.environ, "HOME": str(self.home), "VSCODE_AGENT_FOLDER": ""},
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout if success else result.stderr

    def test_index_selects_registered_copy_and_round_trips(self):
        stale = self.install("stale", "9.0.0")
        active = self.install("different-folder", "2.1.3", CUSTOM + PREVIEW)
        active.chmod(0o640)
        (self.root / "extensions.json").write_text('[{"relativeLocation":"different-folder"}]')
        self.assertIn("original", self.cli("check"))
        self.assertFalse(self.backups.exists())
        self.cli("apply")
        self.cli("apply")
        self.assertIn("patched", self.cli("check"))
        self.assertEqual(stale.read_bytes(), PREVIEW)
        self.assertEqual(active.read_bytes(), CUSTOM + PATCHED)
        self.assertEqual(active.stat().st_mode & 0o777, 0o640)
        self.cli("restore")
        self.cli("restore")
        self.assertEqual(active.read_bytes(), CUSTOM + PREVIEW)

    def test_explicit_installation_and_separate_backups(self):
        first = self.install("a", "1")
        self.cli("apply")
        data = b"createWebviewPanel('reader', title, col, { other: 1, enableFindWidget: true })"
        second = self.install("b", "2", data)
        self.assertIn("--extension-dir", self.cli("apply", success=False))
        self.assertEqual(second.read_bytes(), data)
        option = ["--extension-dir", self.root / "b"]
        self.cli("apply", *option)
        self.assertEqual(second.read_bytes(), data.replace(b"true", b"false"))
        self.cli("restore", *option)
        self.assertEqual(second.read_bytes(), data)
        self.assertEqual(first.read_bytes(), PATCHED)
        self.assertEqual(len(list(self.backups.glob("*.bak"))), 2)

    def test_rejects_ambiguous_or_unsupported_code(self):
        bundle = self.install("mpe", "1")
        for code in (
            CUSTOM,
            PREVIEW + PREVIEW,
            PREVIEW.replace(b"!0", b"config.find"),
            b'createWebviewPanel("reader",t,i,opts),other(x,{enableFindWidget:true})',
        ):
            bundle.write_bytes(code)
            self.cli("apply", success=False)
            self.assertEqual(bundle.read_bytes(), code)
        self.assertFalse(self.backups.exists())

    def test_ignores_an_unrelated_extension_with_the_same_bundle_text(self):
        other = self.install("other", "1")
        manifest = self.root / "other/package.json"
        package = json.loads(manifest.read_bytes())
        package["contributes"]["commands"] = [{"command": "reader.openPreviewToTheSide"}]
        manifest.write_text(json.dumps(package))
        self.assertIn("MPE not found", self.cli("apply", success=False))
        self.assertEqual(other.read_bytes(), PREVIEW)
        self.assertFalse(self.backups.exists())

    def test_restore_never_overwrites_unrelated_changes(self):
        bundle = self.install("mpe", "1", PATCHED)
        self.cli("restore", success=False)
        self.assertEqual(bundle.read_bytes(), PATCHED)
        self.backups.mkdir(parents=True)
        backup = self.backups / "example.renamed-1.extension.js.bak"
        backup.write_bytes(PREVIEW)
        self.cli("restore")
        self.assertEqual(bundle.read_bytes(), PREVIEW)
        for data, action in [(CUSTOM + PREVIEW, "apply"), (CUSTOM + PATCHED, "restore")]:
            bundle.write_bytes(data)
            self.cli(action, success=False)
            self.assertEqual(bundle.read_bytes(), data)
            self.assertEqual(backup.read_bytes(), PREVIEW)


if __name__ == "__main__":
    unittest.main()
