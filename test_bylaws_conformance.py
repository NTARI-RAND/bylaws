import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CHECKOUT = Path(__file__).resolve().parent
SUITE = CHECKOUT / "bylaws-conformance-suite.py"


def load_suite():
    spec = importlib.util.spec_from_file_location("bylaws_suite", SUITE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


suite = load_suite()


def entry(articles, appendix=False, reserved=(), draft=False):
    return {"articles": articles, "appendix": appendix,
            "reserved": list(reserved), "draft": draft}


def instrument(articles, version_line="**P1-001 · Version 9.9 · 2026-01-01**",
               appendix=False, extra=""):
    """A small instrument with one provision in each article. `extra` is
    added to the text of provision 1.1."""
    parts = ["# Bylaws", "", version_line, "", "---", "", "## Preamble", "",
             "Text.", ""]
    for n in range(1, articles + 1):
        text = "Text." + (" " + extra if n == 1 and extra else "")
        parts += ["## Article %s — Title" % suite.roman(n), "",
                  "**%d.1 First.** %s" % (n, text), ""]
    if appendix:
        parts += ["## Appendix", "", "Text.", ""]
    return "\n".join(parts)


class ConformanceCLITests(unittest.TestCase):
    def run_suite(self, directory, *args):
        result = subprocess.run(
            [sys.executable, str(SUITE), *args],
            cwd=directory,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RESULT: all checks PASS", result.stdout)
        return result.stdout

    def test_default_document_is_found_outside_the_checkout(self):
        expected = self.run_suite(CHECKOUT)
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.run_suite(directory), expected)

    def test_explicit_relative_document_is_found_from_the_callers_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            copy_dir = Path(directory) / "copy"
            copy_dir.mkdir()
            for source in CHECKOUT.glob("P1-001_Bylaws_v1.0*.md"):
                destination = source.name.replace("P1-001", "Copy", 1)
                shutil.copyfile(source, copy_dir / destination)
            shutil.copytree(CHECKOUT / "Historical Docs", copy_dir / "Historical Docs")

            output = self.run_suite(directory, "--doc", "copy/Copy_Bylaws_v1.0.md")
            self.assertIn("Bylaws conformance: Copy_Bylaws_v1.0.md", output)

    def test_all_checks_every_version_beside_the_suite(self):
        with tempfile.TemporaryDirectory() as directory:
            output = self.run_suite(directory, "--all")
        names = [Path(p).name for p in suite.instruments(str(CHECKOUT))]
        self.assertTrue(names)
        for name in names:
            self.assertIn("Bylaws conformance: " + name, output)
        self.assertIn("RESULT: all checks PASS for %d instruments" % len(names),
                      output)

    def test_all_and_doc_cannot_be_combined(self):
        result = subprocess.run(
            [sys.executable, str(SUITE), "--all", "--doc", "x.md"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)


class VersionTableTests(unittest.TestCase):
    def test_the_entry_sets_the_article_count(self):
        doc = instrument(18)
        self.assertTrue(suite.check_structure(doc, "9.9", entry(18)).ok)
        result = suite.check_structure(doc, "9.9", entry(16))
        self.assertFalse(result.ok)
        self.assertIn("expected", result.detail)

    def test_the_numbering_follows_the_entry(self):
        doc = instrument(18)
        self.assertTrue(suite.check_numbering(doc, entry(18)).ok)
        result = suite.check_numbering(doc, entry(16))
        self.assertFalse(result.ok)
        self.assertIn("do not match 16 articles", result.detail)

    def test_an_unregistered_version_fails(self):
        result = suite.check_structure(instrument(3), "9.9", None)
        self.assertFalse(result.ok)
        self.assertIn("version 9.9 is not registered in VERSIONS", result.detail)

    def test_the_appendix_follows_the_entry(self):
        missing = suite.check_structure(instrument(2), "9.9",
                                        entry(2, appendix=True))
        self.assertIn("appendix absent", missing.detail)
        extra = suite.check_structure(instrument(2, appendix=True), "9.9",
                                      entry(2))
        self.assertIn("appendix present", extra.detail)

    def test_every_version_beside_the_suite_is_registered(self):
        for path in suite.instruments(str(CHECKOUT)):
            key = suite.version_key(suite.filename_version(path))
            self.assertIn(key, suite.VERSIONS, path)

    def test_the_bootstrap_board_edition_is_registered(self):
        self.assertEqual(suite.VERSIONS["Bootstrap Board 1.0"]["articles"], 18)
        self.assertFalse(suite.VERSIONS["Bootstrap Board 1.0"]["draft"])
        self.assertFalse(suite.VERSIONS["1.0"]["draft"])

    def test_versions_are_found_with_and_without_an_edition(self):
        with tempfile.TemporaryDirectory() as directory:
            for name in ["P1-001_Bylaws_Bootstrap-Board_v1.0.md",
                         "P1-001_Bylaws_Bootstrap-Board_v1.0.ar.md",
                         "P1-001_Bylaws_v1.1.md",
                         "P1-001_Bylaws_v1.0.md",
                         "P1-001_Bylaws_v1.0.ar.md"]:
                (Path(directory) / name).write_text("x", encoding="utf-8")
            names = [Path(p).name for p in suite.instruments(directory)]
        self.assertEqual(names, ["P1-001_Bylaws_v1.0.md",
                                 "P1-001_Bylaws_v1.1.md",
                                 "P1-001_Bylaws_Bootstrap-Board_v1.0.md"])


class ReferenceTests(unittest.TestCase):
    RESERVED = [("1.5", "1.10")]

    def check(self, extra, reserved=()):
        return suite.check_cross_references(instrument(1, extra=extra),
                                            entry(1, reserved=reserved))

    def test_a_stated_reserved_range_resolves(self):
        result = self.check("Records are added as §§1.5–1.10. See §1.7.",
                            self.RESERVED)
        self.assertTrue(result.ok, result.detail)
        self.assertIn("reserved: §§1.5–1.10", result.detail)

    def test_a_number_outside_the_reserved_range_dangles(self):
        result = self.check("Records are added as §§1.5–1.10. See §1.11.",
                            self.RESERVED)
        self.assertFalse(result.ok)
        self.assertIn("dangling: §1.11", result.detail)

    def test_a_reservation_that_the_text_no_longer_states_fails(self):
        result = self.check("See §1.1.", self.RESERVED)
        self.assertFalse(result.ok)
        self.assertIn("reserved §§1.5–1.10 is not stated in the text",
                      result.detail)

    def test_the_last_number_of_a_range_must_resolve(self):
        result = self.check("See §§1.1–1.3.")
        self.assertFalse(result.ok)
        self.assertIn("dangling: §1.3", result.detail)


class HeaderTests(unittest.TestCase):
    BOOTSTRAP = "**P1-001 · Bootstrap Board v1.0 · 2026-12-02**"

    def check(self, version_line, filename, extra=""):
        doc = instrument(1, version_line, extra=extra)
        return suite.check_version(doc, filename)

    def test_an_edition_in_both_places_passes(self):
        result = self.check(self.BOOTSTRAP, "P1-001_Bylaws_Bootstrap-Board_v1.0.md")
        self.assertTrue(result.ok, result.detail)
        self.assertEqual("version Bootstrap Board 1.0", result.detail)

    def test_an_edition_is_not_the_version_without_one(self):
        result = self.check(self.BOOTSTRAP, "P1-001_Bylaws_v1.0.md")
        self.assertFalse(result.ok)
        self.assertEqual("filename says 1.0, header says Bootstrap Board 1.0",
                         result.detail)

    def test_the_number_is_compared_too(self):
        result = self.check(self.BOOTSTRAP, "P1-001_Bylaws_Bootstrap-Board_v2.0.md")
        self.assertFalse(result.ok)
        self.assertIn("filename says Bootstrap Board 2.0", result.detail)

    def test_the_version_form_passes(self):
        result = self.check("**P1-001 · Version 1.1 (draft) · pending adoption**",
                            "P1-001_Bylaws_v1.1.md")
        self.assertTrue(result.ok, result.detail)

    def test_a_version_in_the_body_is_not_the_header(self):
        result = self.check("**P1-001 · 2026-01-01**", "P1-001_Bylaws_v2.0.md",
                            extra="Version 2.0 was adopted.")
        self.assertFalse(result.ok)
        self.assertEqual("no version in the header", result.detail)


class TranslationTests(unittest.TestCase):
    def check(self, draft):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "P1-001_Bylaws_Bootstrap-Board_v1.0.md"
            path.write_text(instrument(1), encoding="utf-8")
            return suite.check_translations(str(path), entry(1, draft=draft))

    def test_a_draft_needs_no_translations(self):
        result = self.check(draft=True)
        self.assertTrue(result.ok, result.detail)
        self.assertIn("draft: translations follow adoption", result.detail)

    def test_an_adopted_version_needs_all_seven(self):
        result = self.check(draft=False)
        self.assertFalse(result.ok)
        self.assertIn("absent: ar", result.detail)


if __name__ == "__main__":
    unittest.main()
