"""Provenance guards for rebuilding setup without changing application bytes."""
import json
from pathlib import Path
import tempfile
import unittest

from build_msi import digest
from rebuild_msi import verify_payload


class BaselinePayloadGuards(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="baseline-guard-"))
        self.rows = []
        for name in ("LocalAI.Desktop.exe", "LocalAI.Core.dll", "Infinity.Verify.exe"):
            path = self.root / name
            path.write_bytes(b"synthetic non-executing fixture")
            self.rows.append({"path": name, "sha256": digest(path)})
        (self.root / "appsettings.json").write_text('{"Models":[]}')
        self.save()

    def save(self):
        (self.root / "installation-manifest.json").write_text(json.dumps({"SourceRevision": "a" * 40, "Files": self.rows}))

    def test_exact_frozen_application_passes(self):
        self.assertEqual(len(verify_payload(self.root)["Files"]), 3)

    def test_changed_file_is_rejected(self):
        (self.root / "LocalAI.Core.dll").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            verify_payload(self.root)

    def test_unlisted_file_is_rejected(self):
        (self.root / "unreviewed.exe").write_bytes(b"extra")
        with self.assertRaises(ValueError):
            verify_payload(self.root)

    def test_duplicate_case_alias_is_rejected(self):
        self.rows.append({**self.rows[0], "path": "LOCALAI.DESKTOP.EXE"})
        self.save()
        with self.assertRaises(ValueError):
            verify_payload(self.root)

    def test_private_config_cannot_enter_file_manifest(self):
        self.rows.append({"path": "appsettings.json", "sha256": digest(self.root / "appsettings.json")})
        self.save()
        with self.assertRaises(ValueError):
            verify_payload(self.root)

    def test_parent_traversal_is_rejected(self):
        self.rows.append({"path": "../outside.exe", "sha256": "0" * 64})
        self.save()
        with self.assertRaises(ValueError):
            verify_payload(self.root)


if __name__ == "__main__":
    unittest.main()
