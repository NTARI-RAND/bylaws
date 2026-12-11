#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Bylaws conformance suite (P1-001).

Version 1.0 of the instrument has 104 numbered provisions and 200 internal
cross references. Nothing about that is self-checking: renumber a provision and
every reference to it keeps pointing at a number that now means something
else, or nothing at all, and the breakage stays invisible until a reader
follows one. This suite makes that failure loud.

What it checks is structure, not meaning. It does not know whether a provision
is wise, lawful, or consistent with the architecture, only that the document is
internally whole:

  * the preamble, the articles in order, and the appendix, as the version
    registers them in VERSIONS
  * provisions run 1..n inside each article with no gaps, and the groups
    match the article count
  * every section cross reference resolves to a provision that exists, or to
    a number that the version reserves and the text states as reserved; both
    ends of a range count
  * every lettered sub-item reference resolves to a sub-item that exists
  * the version in the header, with its edition if it has one, agrees with
    the version in the filename
  * no personal data beyond the organizational footer
  * the translations named beside the instrument are all present, unless
    VERSIONS records the version as a draft: translations follow adoption
  * the prior instruments are preserved

A registry binding provisions to the architecture's invariants, in the manner
of the JFA suite, is deliberately not here yet. That requires deciding which
provisions are load bearing, which is a governance judgment rather than a
mechanical one.

Usage:

  python bylaws-conformance-suite.py              # check the adopted instrument
  python bylaws-conformance-suite.py --doc PATH   # check another copy
  python bylaws-conformance-suite.py --all        # check every version beside
                                                  # the suite, as CI does

Exit code 0 when every check passes, 1 otherwise. Standard library only.
"""

from __future__ import print_function

import argparse
import collections
import glob
import io
import os
import re
import sys

Result = collections.namedtuple("Result", "name ok detail")

SUITE_DIR = os.path.dirname(os.path.realpath(__file__))
DOC_DEFAULT = os.path.join(SUITE_DIR, "P1-001_Bylaws_v1.0.md")

# A version of the instrument as it is named beside the suite:
# P1-001_Bylaws_v1.0.md, or with an edition before the number,
# P1-001_Bylaws_Bootstrap-Board_v1.0.md. Translations, such as
# P1-001_Bylaws_v1.0.ar.md, do not match.
INSTRUMENT_RE = re.compile(r"^P1-001_Bylaws_(?:[A-Za-z][A-Za-z-]*_)?v\d+\.\d+\.md$")

# Each version of the instrument, by its edition and number as the version
# line gives them: "1.0" for "Version 1.0", and "Bootstrap Board 1.0" for
# "Bootstrap Board v1.0". For each: how many articles it has, whether an
# appendix closes it, the section numbers it reserves for text still to be
# added, as (first, last), both included, and whether it is still a draft.
#
# A reference to a reserved number is not dangling, but only while the text
# states the reservation as a range; Bootstrap Board v1.0 §18.4 says the
# bootstrap records "shall be added to these bylaws as §§18.5–18.10".
# A draft needs no translations: they follow adoption, so the change that
# records an adoption sets "draft" to False and adds the translations.
# A new version registers here; until it does, B1 fails.
VERSIONS = {
    "1.0": {"articles": 16, "appendix": True, "reserved": [], "draft": False},
    "1.1": {"articles": 16, "appendix": True, "reserved": [], "draft": True},
    "Bootstrap Board 1.0": {"articles": 18, "appendix": False,
                            "reserved": [("18.5", "18.10")], "draft": False},
}

TRANSLATIONS = ["ar", "es", "fr", "hi", "pt", "tok", "zh"]

FOOTER_EMAIL = "info@ntari.org"

SECTION_SIGN = u"§"
MIDDLE_DOT = u"·"
EN_DASH = u"–"
DASHES = u"–—-"

# A provision heading, e.g.  **9.10 The covenant's binding rules.**
PROVISION_RE = re.compile(r"^\*\*(\d+)\.(\d+)", re.M)
# A cross reference, e.g.  section 9.10, with or without a space after the sign
SECTION_REF_RE = re.compile(SECTION_SIGN + r"\s?(\d+\.\d+)")
# A range of sections, e.g.  §§6.12–6.14. SECTION_REF_RE already reads the
# first number, so a range adds its last number.
RANGE_REF_RE = re.compile(SECTION_SIGN * 2 + r"\s?(\d+\.\d+)(?:\([a-z]\))?\s?["
                          + DASHES + r"]\s?(?:" + SECTION_SIGN + r"\s?)?(\d+\.\d+)")
# A lettered sub-item reference, e.g.  section 3.2(e)
SUBITEM_REF_RE = re.compile(SECTION_SIGN + r"\s?(\d+\.\d+)\(([a-z])\)")
# One field of the version line: "Version 1.1 (draft)", "v1.0", or an edition
# before the number, "Bootstrap Board v1.0"
VERSION_FIELD_RE = re.compile(r"^(?:(.+?)\s+)?(?:Version\s+|v)(\d+\.\d+)\b")
# A version anywhere in the header, for a document with no version line
HEADER_VERSION_RE = re.compile(r"(?:\bVersion\s+|\bv)(\d+\.\d+)")
# The version in a filename, with its edition if it has one
FILE_VERSION_RE = re.compile(r"_Bylaws_(?:([A-Za-z][A-Za-z-]*)_)?v(\d+\.\d+)\.")


def read(path):
    return io.open(path, encoding="utf-8", errors="replace").read()


def roman(n):
    """1 -> I, 18 -> XVIII; enough for any article count below 40."""
    out = ""
    for value, numeral in ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= value:
            out += numeral
            n -= value
    return out


def section_key(ref):
    """'9.10' -> [9, 10], so that 9.10 sorts after 9.9."""
    return [int(p) for p in ref.split(".")]


def provision_bodies(doc):
    """Map '9.10' to the text of that provision, up to the next heading."""
    bodies = {}
    pattern = re.compile(r"^\*\*(\d+\.\d+)(.*?)(?=^\*\*\d+\.\d+|^## |\Z)",
                         re.M | re.S)
    for m in pattern.finditer(doc):
        bodies[m.group(1)] = m.group(2)
    return bodies


def defined_provisions(doc):
    return set("%s.%s" % (a, b) for a, b in PROVISION_RE.findall(doc))


def header_block(doc):
    """The text before the preamble: the title, the version line and any
    status note."""
    return re.split(r"^## Preamble", doc, maxsplit=1, flags=re.M)[0]


def version_line(doc):
    """The bold line under the title, e.g. **P1-001 · Version 1.0 · 2026-08-31**"""
    m = re.search(r"^\*\*P1-001[^\n]*", header_block(doc), re.M)
    return m.group(0) if m else ""


def header_version(doc):
    """(edition, number) from the version line: (None, '1.0') for
    'Version 1.0', ('Bootstrap Board', '1.0') for 'Bootstrap Board v1.0'.
    None if the header gives no version."""
    for field in version_line(doc).split(MIDDLE_DOT):
        m = VERSION_FIELD_RE.match(field.strip(" *"))
        if m:
            return m.group(1), m.group(2)
    m = HEADER_VERSION_RE.search(header_block(doc))
    return (None, m.group(1)) if m else None


def filename_version(path):
    """(edition, number) from the filename: P1-001_Bylaws_v1.0.md gives
    (None, '1.0'), P1-001_Bylaws_Bootstrap-Board_v1.0.md gives
    ('Bootstrap Board', '1.0'). None if the name carries no version."""
    name = os.path.basename(path)
    m = FILE_VERSION_RE.search(name)
    if m:
        edition = m.group(1).replace("-", " ") if m.group(1) else None
        return edition, m.group(2)
    m = re.search(r"_v(\d+\.\d+)\.", name)
    return (None, m.group(1)) if m else None


def version_key(version):
    """(None, '1.0') -> '1.0'; ('Bootstrap Board', '1.0') ->
    'Bootstrap Board 1.0', the form VERSIONS uses."""
    if not version:
        return None
    edition, number = version
    return "%s %s" % (edition, number) if edition else number


def in_reserved(ref, reserved):
    article, number = section_key(ref)
    for first, last in reserved:
        (a1, n1), (a2, n2) = section_key(first), section_key(last)
        if a1 == article == a2 and n1 <= number <= n2:
            return True
    return False


def reserved_label(first, last):
    return SECTION_SIGN * 2 + first + EN_DASH + last


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------

def check_structure(doc, version, entry):
    name = "B1 preamble, articles in order, appendix, as the version registers"
    if entry is None:
        return Result(name, False,
                      "version %s is not registered in VERSIONS" % version
                      if version
                      else "no version in the filename or the header")
    problems = []
    if not re.search(r"^## Preamble", doc, re.M):
        problems.append("preamble absent")
    want = [roman(n) for n in range(1, entry["articles"] + 1)]
    found = re.findall(r"^## Article ([IVX]+)", doc, re.M)
    if found != want:
        problems.append("articles %s, expected %s" % (found, want))
    appendix = bool(re.search(r"^## Appendix", doc, re.M))
    if entry["appendix"] and not appendix:
        problems.append("appendix absent")
    if appendix and not entry["appendix"]:
        problems.append("appendix present, but version %s has none" % version)
    return Result(name, not problems,
                  "; ".join(problems) if problems
                  else "version %s: preamble, %d articles, %s"
                       % (version, entry["articles"],
                          "appendix" if entry["appendix"] else "no appendix"))


def check_numbering(doc, entry):
    problems = []
    groups = collections.defaultdict(list)
    for a, b in PROVISION_RE.findall(doc):
        groups[int(a)].append(int(b))
    for key in sorted(groups):
        got = sorted(groups[key])
        want = list(range(1, len(got) + 1))
        if got != want:
            missing = [n for n in want if n not in got]
            problems.append("article %d: provisions %s%s"
                            % (key, got,
                               " (gaps at %s)" % missing if missing else ""))
    articles = (entry["articles"] if entry
                else len(re.findall(r"^## Article [IVX]+", doc, re.M)))
    if groups and sorted(groups) != list(range(1, articles + 1)):
        problems.append("provision groups %s do not match %d articles"
                        % (sorted(groups), articles))
    total = sum(len(v) for v in groups.values())
    return Result("B2 provisions numbered 1..n inside each article",
                  not problems,
                  "; ".join(problems) if problems
                  else "%d provisions across %d articles" % (total, len(groups)))


def check_cross_references(doc, entry):
    name = "B3 every section cross reference resolves"
    reserved = entry["reserved"] if entry else []
    defined = defined_provisions(doc)
    ranges = RANGE_REF_RE.findall(doc)
    refs = SECTION_REF_RE.findall(doc) + [last for _, last in ranges]
    dangling = sorted(set(r for r in refs
                          if r not in defined and not in_reserved(r, reserved)),
                      key=section_key)
    problems = []
    if dangling:
        problems.append("dangling: "
                        + ", ".join(SECTION_SIGN + d for d in dangling))
    for first, last in reserved:
        if (first, last) not in ranges:
            problems.append("reserved %s is not stated in the text"
                            % reserved_label(first, last))
    if problems:
        return Result(name, False, "; ".join(problems))
    detail = "%d references, %d distinct, all resolve" % (len(refs),
                                                          len(set(refs)))
    if reserved:
        detail += "; reserved: " + ", ".join(reserved_label(f, l)
                                              for f, l in reserved)
    return Result(name, True, detail)


def check_sub_items(doc):
    bodies = provision_bodies(doc)
    refs = SUBITEM_REF_RE.findall(doc)
    missing = []
    for num, letter in sorted(set(refs)):
        body = bodies.get(num, "")
        if not re.search(r"^\(%s\)" % letter, body, re.M):
            missing.append("%s%s(%s)" % (SECTION_SIGN, num, letter))
    return Result("B4 every lettered sub-item reference resolves", not missing,
                  ("unresolved: " + ", ".join(missing)) if missing
                  else "%d sub-item references, all resolve" % len(set(refs)))


def check_version(doc, doc_path):
    name = "B5 header version agrees with the filename"
    from_file = version_key(filename_version(doc_path))
    from_header = version_key(header_version(doc))
    if not from_file:
        return Result(name, True, "filename carries no version; header only")
    if not from_header:
        return Result(name, False, "no version in the header")
    ok = from_file == from_header
    return Result(name, ok,
                  "version %s" % from_header if ok
                  else "filename says %s, header says %s"
                       % (from_file, from_header))


def check_no_pii(doc):
    emails = set(re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", doc))
    emails.discard(FOOTER_EMAIL)
    return Result("B6 no personal data beyond the organizational footer",
                  not emails,
                  ("unexpected addresses: " + ", ".join(sorted(emails)))
                  if emails else "")


def check_translations(doc_path, entry):
    name = "B7 translations present beside the instrument"
    base, ext = os.path.splitext(os.path.abspath(doc_path))
    missing = [code for code in TRANSLATIONS
               if not os.path.isfile("%s.%s%s" % (base, code, ext))]
    if not missing:
        return Result(name, True, "%d translations present" % len(TRANSLATIONS))
    if entry and entry["draft"]:
        return Result(name, True, "draft: translations follow adoption; absent: "
                      + ", ".join(missing))
    return Result(name, False, "absent: " + ", ".join(missing))


def check_history(doc_path):
    hist = os.path.join(os.path.dirname(os.path.abspath(doc_path)),
                        "Historical Docs")
    if not os.path.isdir(hist):
        return Result("B8 prior instruments preserved", False,
                      "Historical Docs absent beside the instrument")
    prior = glob.glob(os.path.join(hist, "P1-001_Bylaws_v*"))
    return Result("B8 prior instruments preserved", bool(prior),
                  "%d prior instruments archived" % len(prior) if prior
                  else "Historical Docs holds no prior P1-001")


# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------

def instruments(directory):
    """Every version of the instrument in the directory: the versions with no
    edition first, then each edition; oldest first inside each."""
    def order(name):
        edition, number = filename_version(name)
        return (edition or "", section_key(number))
    names = sorted((n for n in os.listdir(directory) if INSTRUMENT_RE.match(n)),
                   key=order)
    return [os.path.join(directory, n) for n in names]


def run_checks(path):
    doc = read(path)
    version = version_key(filename_version(path) or header_version(doc))
    entry = VERSIONS.get(version)
    return [
        check_structure(doc, version, entry),
        check_numbering(doc, entry),
        check_cross_references(doc, entry),
        check_sub_items(doc),
        check_version(doc, path),
        check_no_pii(doc),
        check_translations(path, entry),
        check_history(path),
    ]


def report(path, results):
    title = "Bylaws conformance: %s" % os.path.basename(path)
    print(title)
    print("-" * len(title))
    for r in results:
        line = "%s %s" % ("[PASS]" if r.ok else "[FAIL]", r.name)
        if r.detail:
            line += " -- " + r.detail
        print(line)
    print()


def main():
    ap = argparse.ArgumentParser(description="Bylaws conformance suite")
    which = ap.add_mutually_exclusive_group()
    which.add_argument("--doc", default=DOC_DEFAULT,
                       help="the copy to check (default: version 1.0 beside "
                            "the suite)")
    which.add_argument("--all", action="store_true",
                       help="check every version of the instrument beside "
                            "the suite")
    args = ap.parse_args()

    if args.all:
        paths = instruments(SUITE_DIR)
        if not paths:
            print("no instruments beside the suite in %s" % SUITE_DIR)
            return 1
    else:
        if not os.path.isfile(args.doc):
            print("no such document: %s" % args.doc)
            return 1
        paths = [args.doc]

    failures = []
    for path in paths:
        results = run_checks(path)
        report(path, results)
        failed = [r for r in results if not r.ok]
        if failed:
            failures.append((path, len(failed)))

    print("This suite checks that the instrument is internally whole. It does")
    print("not check that a provision is wise, lawful, or consistent with the")
    print("architecture; those bind a reader, not a parser.")
    print()

    if not failures:
        print("RESULT: all checks PASS"
              + (" for %d instruments" % len(paths) if args.all else ""))
        return 0
    if args.all:
        print("RESULT: %d of %d instruments FAILED: %s"
              % (len(failures), len(paths),
                 ", ".join("%s (%d)" % (os.path.basename(p), n)
                           for p, n in failures)))
    else:
        print("RESULT: %d check(s) FAILED" % failures[0][1])
    return 1


if __name__ == "__main__":
    sys.exit(main())
