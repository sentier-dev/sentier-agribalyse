"""The record of ADEME's AGRIBALYSE 4.0 release, and the script that fetches and verifies it.
No test here reaches the network."""

import contextlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("agribalyse_release", ROOT / "scripts/agribalyse_release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class Manifest(unittest.TestCase):
    def setUp(self):
        self.record = json.loads(release.MANIFEST.read_text(encoding="utf-8"))

    def test_it_names_the_published_release_and_its_licence(self):
        dois = [d["doi"] for d in self.record["datasets"]]
        self.assertIn("doi:10.57745/8DDAKF", dois)
        self.assertEqual(len(dois), len(set(dois)))
        for dataset in self.record["datasets"]:
            self.assertEqual(dataset["licence"], "etalab 2.0", dataset["doi"])
            self.assertTrue(dataset["release_time"], dataset["doi"])

    def test_every_file_has_a_size_and_a_sha256(self):
        files = list(release.wanted(self.record))
        self.assertEqual(len(files), 31)
        for folder, name, url, size, digest in files:
            self.assertRegex(digest, r"^[0-9a-f]{64}$", name)
            self.assertGreater(size, 0, name)
            self.assertTrue(url.startswith("https://entrepot.recherche.data.gouv.fr/api/access/datafile/"), name)
            self.assertNotIn("/", name)
            self.assertRegex(folder, r"^[a-z0-9.-]+$")

    def test_an_ingested_table_is_fetched_with_its_original(self):
        names = {name: url for _, name, url, _, _ in release.wanted(self.record)}
        self.assertIn("Metadata_Livestock_AGB4.tab", names)
        self.assertTrue(names["AGB4_Metadata_Livestock.xlsx"].endswith("?format=original"))

    def test_the_food_workbook_is_one_of_the_files(self):
        self.assertIn(release.FOOD_WORKBOOK, {(f, n) for f, n, _, _, _ in release.wanted(self.record)})


class Verify(unittest.TestCase):
    def test_missing_and_altered_files_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder, name = release.FOOD_WORKBOOK
            (Path(tmp) / folder).mkdir()
            (Path(tmp) / folder / name).write_bytes(b"not the workbook")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = release.verify(Path(tmp))
            self.assertEqual(code, 1)
            self.assertIn(f"DIFFERENT {folder}/{name}", out.getvalue())
            self.assertRegex(out.getvalue(), r"0 of 31 files match the manifest; 30 missing, 1 different")

    def test_synthese_refuses_a_workbook_it_cannot_verify(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(release.synthese(Path(tmp)), 1)


class Ignored(unittest.TestCase):
    def test_the_downloaded_files_stay_out_of_git(self):
        rules = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("source/agribalyse-4.0/files/", rules)
        self.assertTrue(re.search(r"files/$", str(release.FILES.relative_to(ROOT)) + "/"))


if __name__ == "__main__":
    unittest.main()
