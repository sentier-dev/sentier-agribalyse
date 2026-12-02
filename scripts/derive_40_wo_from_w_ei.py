"""Derive ADEME's "WO ecoinvent" AGB 4.0 export from the licensed "W ecoinvent" one.

EVEA's 2026-10-20 final dump ships only the export WITH ecoinvent
(``source/AGB40_W_EI.CSV``); the pipeline reads the export WITHOUT it
(``source/AGB40_WO_EI.CSV``). Measured on the 2026-07-30 pair (both files
exported the same day from the same project), the WO export is the W/EI export
with exactly two edits:

1. every ``… - Copied from Ecoinvent U`` process block is renamed to its
   ecoinvent library name and emptied of exchanges (products, parameters,
   comment and documentation stay);
2. every reference to such a block (materials, electricity, waste to
   treatment, avoided products) is rewritten to the same library name.

The library name comes from a name map built from a local W/EI + WO pair
(identifier join; 2,742 names on the July pair, none ambiguous) and, for names
the map lacks, from the block comment ``Original name from ecoinvent 3.11: …``
(the comment carries the name but not always the ``Cut-off, S/U`` marker, which
the technosphere matcher and the deletion derivation ignore). The name map is
W/EI-derived ecoinvent nomenclature and stays gitignored, like the ADEME
targets datapackage.

Usage::

    python scripts/derive_40_wo_from_w_ei.py build-name-map --w-ei OLD_W.CSV --wo OLD_WO.CSV [--out MAP.json]
    python scripts/derive_40_wo_from_w_ei.py derive [--w-ei W.CSV] [--out WO.CSV] [--name-map MAP.json]
    python scripts/derive_40_wo_from_w_ei.py compare A.CSV B.CSV [--json REPORT.json]
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

ENCODING = "latin-1"
EOL = "\r\n"
COPIED_SUFFIX_RE = re.compile(r"\s*-\s*Copied from Ecoinvent(?:\s*\{[^}]*\})?(?:\s+U)?\s*$")
_COMMENT_RULES = (
    re.compile(r"Original name from ecoinvent [0-9.]+:\s*(.+?)(?:\x7f|$)"),
    re.compile(r"original ecoinvent name:\s*(.+?\|\s*Cut-off, [SU])"),
)
_NAME_END_RE = re.compile(r"^(.*?\|\s*Cut-off, [SU])")
EXCHANGE_SECTIONS = frozenset(
    {
        "Avoided products",
        "Resources",
        "Materials/fuels",
        "Electricity/heat",
        "Emissions to air",
        "Emissions to water",
        "Emissions to soil",
        "Final waste flows",
        "Non material emissions",
        "Social issues",
        "Economic issues",
        "Waste to treatment",
    }
)
REFERENCE_SECTIONS = frozenset(
    {"Avoided products", "Materials/fuels", "Electricity/heat", "Waste to treatment"}
)
PRODUCT_SECTIONS = ("Products", "Waste treatment")
VOLATILE_SECTIONS = frozenset({"Date", "Record", "Generator"})


@dataclass(frozen=True)
class Section:
    """One ``header`` plus its raw lines up to the next header (content
    lines first, then the blank terminator(s))."""

    header: str
    raw: tuple[str, ...]

    @property
    def content(self) -> tuple[str, ...]:
        end = next((i for i, line in enumerate(self.raw) if line == ""), len(self.raw))
        return self.raw[:end]

    def emptied(self) -> Section:
        return Section(self.header, ("",))

    def with_content(self, content: Sequence[str]) -> Section:
        return Section(self.header, (*content, *self.raw[len(self.content) :]))


@dataclass(frozen=True)
class Block:
    kind: str
    prefix: tuple[str, ...]
    sections: tuple[Section, ...]
    _index: Mapping[str, int] = field(default_factory=dict, repr=False, compare=False)

    def section(self, header: str) -> Section | None:
        i = self._index.get(header)
        return None if i is None else self.sections[i]

    def identifier(self) -> str | None:
        sec = self.section("Process identifier")
        return sec.content[0] if sec and sec.content else None

    def product_name(self) -> str | None:
        names = self.product_names()
        return names[0] if names else None

    def product_names(self) -> tuple[str, ...]:
        """Every product (co-product) name of the block, Products first."""
        return tuple(
            _first_field(line)
            for header in PRODUCT_SECTIONS
            if (sec := self.section(header)) is not None
            for line in sec.content
        )

    def comment(self) -> str:
        sec = self.section("Comment")
        return " ".join(sec.content) if sec else ""

    def replace(self, new_sections: Mapping[str, Section]) -> Block:
        sections = tuple(new_sections.get(s.header, s) for s in self.sections)
        return Block(self.kind, self.prefix, sections, self._index)


def _first_field(line: str) -> str:
    return line.split(";", 1)[0]


def _is_header(prev: str, line: str) -> bool:
    return prev == "" and line != ""


def parse_block(kind: str, body: Sequence[str]) -> Block:
    """``body`` = the lines between the ``kind`` line and ``End``."""
    i = 0
    while i < len(body) and body[i] == "":
        i += 1
    prefix = tuple(body[:i])
    sections: list[Section] = []
    while i < len(body):
        header = body[i]
        j = i + 1
        while j < len(body) and not _is_header(body[j - 1], body[j]):
            j += 1
        sections.append(Section(header, tuple(body[i + 1 : j])))
        i = j
    index = {s.header: k for k, s in enumerate(sections)}
    return Block(kind, prefix, tuple(sections), index)


def serialize_block(block: Block) -> list[str]:
    out = [block.kind, *block.prefix]
    for sec in block.sections:
        out.append(sec.header)
        out.extend(sec.raw)
    out.append("End")
    return out


def _read_lines(path: Path) -> list[str]:
    text = path.read_bytes().decode(ENCODING)
    return text.split(EOL)


def iter_blocks(lines: Sequence[str]) -> Iterator[tuple[int, int, str]]:
    """Yield ``(start, end, kind)`` for every ``<kind> … End`` block, where
    ``start`` is the kind line and ``end`` the ``End`` line (inclusive)."""
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line and (i == 0 or lines[i - 1] == "") and not line.startswith("{") and line != "End":
            j = i + 1
            while j < n and lines[j] != "End":
                j += 1
            if j < n:
                yield i, j, line
                i = j + 1
                continue
        i += 1


def iter_process_blocks(path: Path) -> Iterator[Block]:
    lines = _read_lines(path)
    for start, end, kind in iter_blocks(lines):
        if kind == "Process":
            yield parse_block(kind, lines[start + 1 : end])


def is_copied_name(name: str | None) -> bool:
    return bool(name) and COPIED_SUFFIX_RE.search(name) is not None


@dataclass(frozen=True)
class NameMap:
    """What a local W/EI + WO pair teaches: ``renames`` (copied name -> library
    name) and ``emptied`` (product names of non-copied blocks, mostly
    ``… - Adapted from Ecoinvent U`` 3.2-era obsoletes, that SimaPro also
    ships empty in the WO export)."""

    renames: Mapping[str, str] = field(default_factory=dict)
    emptied: frozenset[str] = frozenset()


@dataclass(frozen=True)
class LibraryNameResolver:
    """Copied-block product name -> ecoinvent library name, in this order:
    the empirical map, the block comment, the bare suffix strip."""

    name_map: Mapping[str, str]

    def resolve(self, copied_name: str, comment: str) -> tuple[str, str]:
        mapped = self.name_map.get(copied_name)
        if mapped is not None:
            return mapped, "map"
        for rule in _COMMENT_RULES:
            m = rule.search(comment)
            if m is not None:
                tail = _NAME_END_RE.match(m.group(1).strip())
                return (tail.group(1) if tail else m.group(1).strip()), "comment"
        return COPIED_SUFFIX_RE.sub("", copied_name).strip(), "suffix"


def _rename_first_field(line: str, renames: Mapping[str, str]) -> str:
    name = _first_field(line)
    new = renames.get(name)
    return line if new is None else new + line[len(name) :]


def _transform_block(block: Block, renames: Mapping[str, str], emptied: frozenset[str]) -> Block:
    """Apply the WO edits to one block: copied blocks are renamed and emptied,
    blocks on the empirical ``emptied`` list are emptied, references are
    rewritten in every block."""
    name = block.product_name()
    copied = is_copied_name(name)
    empty = copied or name in emptied
    changes: dict[str, Section] = {}
    for sec in block.sections:
        if empty and sec.header in EXCHANGE_SECTIONS:
            if sec.content:  # an already-empty section is left byte-identical
                changes[sec.header] = sec.emptied()
        elif copied and sec.header in PRODUCT_SECTIONS and sec.content:
            # every product line: co-products of a copied block are copied too
            content = [_rename_first_field(line, renames) for line in sec.content]
            if content != list(sec.content):
                changes[sec.header] = sec.with_content(content)
        elif sec.header in REFERENCE_SECTIONS and sec.content:
            content = [_rename_first_field(line, renames) for line in sec.content]
            if content != list(sec.content):
                changes[sec.header] = sec.with_content(content)
    return block.replace(changes) if changes else block


def _collect_renames(
    lines: Sequence[str], resolver: LibraryNameResolver
) -> tuple[dict[str, str], collections.Counter]:
    renames: dict[str, str] = {}
    how = collections.Counter()
    for start, end, kind in iter_blocks(lines):
        if kind != "Process":
            continue
        block = parse_block(kind, lines[start + 1 : end])
        if not is_copied_name(block.product_name()):
            continue
        for name in block.product_names():
            if is_copied_name(name) and name not in renames:
                renames[name], source = resolver.resolve(name, block.comment())
                how[source] += 1
    return renames, how


def derive(w_ei: Path, out: Path, *, name_map: NameMap) -> dict:
    """Write the WO-equivalent export of ``w_ei`` to ``out``; return a report."""
    lines = _read_lines(w_ei)
    renames, how = _collect_renames(lines, LibraryNameResolver(name_map.renames))
    n_emptied_by_list = 0
    out_lines: list[str] = []
    cursor = 0
    n_blocks = n_refs = 0
    for start, end, kind in iter_blocks(lines):
        out_lines.extend(lines[cursor:start])
        if kind == "Process":
            block = parse_block(kind, lines[start + 1 : end])
            new = _transform_block(block, renames, name_map.emptied)
            n_blocks += new is not block
            n_emptied_by_list += block.product_name() in name_map.emptied
            n_refs += sum(
                1
                for s in new.sections
                if s.header in REFERENCE_SECTIONS
                for a, b in zip(block.section(s.header).content, s.content, strict=False)
                if a != b
            )
            out_lines.extend(serialize_block(new))
        else:
            out_lines.extend(lines[start : end + 1])
        cursor = end + 1
    out_lines.extend(lines[cursor:])
    out.write_bytes(EOL.join(out_lines).encode(ENCODING))
    return {
        "w_ei": str(w_ei),
        "out": str(out),
        "copied_blocks": len(renames),
        "resolved_by": dict(how),
        "emptied_by_list": n_emptied_by_list,
        "blocks_changed": n_blocks,
        "reference_lines_rewritten": n_refs,
        "renames": renames,
    }


def _has_exchanges(block: Block) -> bool:
    return any(sec.content for sec in block.sections if sec.header in EXCHANGE_SECTIONS)


def _names_by_identifier(path: Path) -> dict[str, tuple[str, bool]]:
    out: dict[str, tuple[str, bool]] = {}
    for block in iter_process_blocks(path):
        ident, name = block.identifier(), block.product_name()
        if ident and name:
            out.setdefault(ident, (name, _has_exchanges(block)))
    return out


def build_name_map(w_ei: Path, wo: Path) -> NameMap:
    """Learn the WO edits from a local pair, joined on ``Process identifier``:
    copied name -> WO library name, plus the non-copied blocks WO empties."""
    w_names, wo_names = _names_by_identifier(w_ei), _names_by_identifier(wo)
    pairs: dict[str, set[str]] = collections.defaultdict(set)
    emptied: set[str] = set()
    for ident, (name, has_content) in w_names.items():
        if ident not in wo_names:
            continue
        wo_name, wo_has_content = wo_names[ident]
        if is_copied_name(name):
            pairs[name].add(wo_name)
        elif has_content and not wo_has_content and name == wo_name:
            emptied.add(name)
    ambiguous = {k: sorted(v) for k, v in pairs.items() if len(v) > 1}
    if ambiguous:
        raise ValueError(f"ambiguous copied names: {json.dumps(ambiguous, indent=1)[:2000]}")
    return NameMap({k: next(iter(v)) for k, v in sorted(pairs.items())}, frozenset(emptied))


def save_name_map(name_map: NameMap, path: Path) -> None:
    payload = {
        "description": "AGB 4.0 W/EI 'Copied from Ecoinvent' product names -> ecoinvent library names as "
        "written by SimaPro in the WO export, plus the non-copied blocks the WO export ships "
        "empty (identifier join on a local W/EI + WO pair). "
        "ecoinvent nomenclature: licensed-local, never committed.",
        "entries": dict(name_map.renames),
        "emptied": sorted(name_map.emptied),
    }
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")


def load_name_map(path: Path) -> NameMap:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return NameMap(dict(payload["entries"]), frozenset(payload.get("emptied", ())))


def _section_signature(block: Block) -> dict[str, tuple[str, ...]]:
    return {s.header: s.raw for s in block.sections if s.header not in VOLATILE_SECTIONS}


def compare_exports(a: Path, b: Path) -> dict:
    """Block-by-block comparison on ``Process identifier`` (volatile
    ``Date`` / ``Record`` / ``Generator`` excluded)."""
    sa = {blk.identifier(): _section_signature(blk) for blk in iter_process_blocks(a)}
    sb = {blk.identifier(): _section_signature(blk) for blk in iter_process_blocks(b)}
    differing: collections.Counter = collections.Counter()
    samples: dict[tuple[str, ...], str] = {}
    identical = 0
    for ident in sa.keys() & sb.keys():
        diff = tuple(
            sorted(
                k
                for k in sa[ident].keys() | sb[ident].keys()
                if sa[ident].get(k) != sb[ident].get(k)
            )
        )
        if diff:
            differing[diff] += 1
            samples.setdefault(diff, ident)
        else:
            identical += 1
    return {
        "a": str(a),
        "b": str(b),
        "blocks_a": len(sa),
        "blocks_b": len(sb),
        "only_a": sorted(sa.keys() - sb.keys()),
        "only_b": sorted(sb.keys() - sa.keys()),
        "identical": identical,
        "differing": dict(differing),
        "samples": samples,
    }


def _default_name_map_path(paths) -> Path:
    return paths.source / "agribalyse-4.0-evea-copied-to-library-names.json"


def _default_paths():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from config.paths import Paths

    return Paths()


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("build-name-map")
    p.add_argument("--w-ei", type=Path, required=True)
    p.add_argument("--wo", type=Path, required=True)
    p.add_argument("--out", type=Path)
    p = sub.add_parser("derive")
    p.add_argument("--w-ei", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--name-map", type=Path)
    p.add_argument("--report", type=Path)
    p = sub.add_parser("compare")
    p.add_argument("a", type=Path)
    p.add_argument("b", type=Path)
    p.add_argument("--json", type=Path)
    args = ap.parse_args(argv)
    paths = _default_paths()
    default_map = _default_name_map_path(paths)
    if args.cmd == "build-name-map":
        out = args.out or default_map
        name_map = build_name_map(args.w_ei, args.wo)
        save_name_map(name_map, out)
        print(
            json.dumps(
                {
                    "entries": len(name_map.renames),
                    "emptied": len(name_map.emptied),
                    "out": str(out),
                },
                indent=1,
            )
        )
    elif args.cmd == "derive":
        map_path = args.name_map or default_map
        if args.name_map is not None and not args.name_map.exists():
            ap.error(f"--name-map {args.name_map} does not exist")
        if map_path.exists():
            name_map = load_name_map(map_path)
        else:
            name_map = NameMap()
            print(
                f"WARNING: name map {map_path} not found; copied blocks are resolved from "
                "comments/suffixes only and no 'emptied' list applies, so the derived WO "
                "file will differ from the documented one (run build-name-map first, "
                "see BOOTSTRAP.md).",
                file=sys.stderr,
            )
        report = derive(
            args.w_ei or paths.agb40_w_ei_csv, args.out or paths.agribalyse_csv, name_map=name_map
        )
        report["name_map"] = str(map_path) if map_path.exists() else None
        if args.report:
            args.report.write_text(
                json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8"
            )
        print(json.dumps({k: v for k, v in report.items() if k != "renames"}, indent=1))
    else:
        report = compare_exports(args.a, args.b)
        printable = {
            **report,
            "differing": {" + ".join(k): v for k, v in report["differing"].items()},
        }
        printable["samples"] = {" + ".join(k): v for k, v in report["samples"].items()}
        if args.json:
            args.json.write_text(json.dumps(printable, indent=1), encoding="utf-8")
        print(
            json.dumps(
                {k: v for k, v in printable.items() if k not in ("only_a", "only_b")}, indent=1
            )
        )
        print(json.dumps({"only_a": len(report["only_a"]), "only_b": len(report["only_b"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
