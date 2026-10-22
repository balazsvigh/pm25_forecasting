"""Public packaging and source integrity checks; browser behavior has its own harness."""
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("site_build", ROOT / "website" / "build.py")
site_build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(site_build)


class HistoricalWebsiteTests(unittest.TestCase):
    def test_build_preserves_all_public_forecasts_and_excludes_research_files(self):
        source = site_build.DEFAULT_DATA
        originals = {p.relative_to(source): hashlib.sha256(p.read_bytes()).hexdigest() for p in source.rglob("*.json")}
        with tempfile.TemporaryDirectory() as temporary:
            output = site_build.build(output=Path(temporary) / "public")
            expected = set(site_build.ASSETS) | {site_build.MARKER} | {f"data/{p.as_posix()}" for p in originals}
            self.assertEqual({p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file()}, expected)
            for name, digest in originals.items():
                self.assertEqual(hashlib.sha256((output / "data" / name).read_bytes()).hexdigest(), digest)
                self.assertEqual(hashlib.sha256((source / name).read_bytes()).hexdigest(), digest)
            self.assertEqual(site_build.build(output=output), output)

    def test_refuses_unmanaged_output_and_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "unmanaged"
            directory.mkdir()
            sentinel = directory / "keep.txt"
            sentinel.write_text("existing user data")
            with self.assertRaises(ValueError):
                site_build.build(output=directory)
            link = Path(temporary) / "link"
            link.symlink_to(directory)
            with self.assertRaises(ValueError):
                site_build.build(output=link)
            self.assertEqual(sentinel.read_text(), "existing user data")

    def test_rejects_catalog_escape_and_changed_forecast_before_replacing_build(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "archive"
            import shutil
            shutil.copytree(site_build.DEFAULT_DATA, source)
            output = site_build.build(source=source, output=Path(temporary) / "public")
            previous = (output / "data" / "manifest.json").read_bytes()
            manifest = json.loads((source / "manifest.json").read_text())
            forecast = source / manifest["forecasts"][0]["url"]
            forecast.write_text("{}")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                site_build.build(source=source, output=output)
            self.assertEqual((output / "data" / "manifest.json").read_bytes(), previous)
            for path in ["../AGENTS.md", "/etc/passwd", "https://example.org/data", "..\\secret.json"]:
                with self.assertRaises(ValueError):
                    site_build.safe_file(source, path)


if __name__ == "__main__":
    unittest.main()
