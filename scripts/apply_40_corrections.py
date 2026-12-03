"""Apply an ADEME / EVEA correction sheet to a local AGB 4.0 SimaPro export.

On 2026-11-24 EVEA sent a last batch of corrections as a small workbook
(``Corrections nov 26.xlsx``: columns "Correction made", "LCI concerned",
"NCI new name") instead of a re-export we could read. This script applies the
sheet to the exports we hold, so the pipeline input matches the published
database:

* ``LCI name changed``: the process is renamed where it is defined and in
  every block that consumes it;
* ``1 flow deleted``: the sheet does not name the flow. In the two LCIs
  concerned (gin and pure alcohol, at consumer) the only flow besides the
  upstream stage is the electricity row commented ``Cooling at consumer``,
  which no longer fits the new "No preparation" name; that row is removed;
* ``Quantity of 1 flow changed``: the sheet gives neither the flow nor the
  amount. The detail comes from EVEA's email of 2026-11-26 and is recorded in
  ``QUANTITY_DETAILS``: in the lowland veal LCI the calf input was entered as a
  number of animals and is multiplied by 48 (kg per calf). The amount is
  written as SimaPro shows it after the correction (``404,0*48``, no
  uncertainty). A quantity change without a recorded detail is left alone and
  listed as pending.

Everything the corrections do not touch stays byte-identical, and a second
run is a no-op.

Usage::

    python scripts/apply_40_corrections.py CORRECTIONS.xlsx [--csv EXPORT.CSV ...] [--report R.json]

Without ``--csv`` both local exports are corrected in place
(``source/AGB40_W_EI.CSV`` and ``source/AGB40_WO_EI.CSV``).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

_DERIVE_SPEC = importlib.util.spec_from_file_location(
    "derive_40_wo_from_w_ei", Path(__file__).resolve().parent / "derive_40_wo_from_w_ei.py"
)
_derive = sys.modules.get(_DERIVE_SPEC.name) or importlib.util.module_from_spec(_DERIVE_SPEC)
if _DERIVE_SPEC.name not in sys.modules:
    sys.modules[_DERIVE_SPEC.name] = _derive
    _DERIVE_SPEC.loader.exec_module(_derive)

DELETED_FLOW_COMMENT = "Cooling at consumer"
HEADER_CELL = "Correction made"
PENDING_STATUS = "not applied: sheet gives no flow or amount"


@dataclass(frozen=True)
class QuantityDetail:
    """Which input of ``lci`` changes and by which factor (not in the sheet)."""

    lci: str
    flow_prefix: str
    factor: int

    @property
    def suffix(self) -> str:
        return f"*{self.factor}"


# A. Esnouf (EVEA), email of 2026-11-26: "For the veal, the input of beef
# cattle have to be multiply by 48" (404,0 -> 404,0*48 = 1,94E4 kg).
QUANTITY_DETAILS: tuple[QuantityDetail, ...] = (
    QuantityDetail(
        lci=(
            "Veal, conventional, fattening system, calves from lowland milk system, "
            "national average, at farm {FR} U"
        ),
        flow_prefix="Beef cattle, calf for fattening, conventional, lowland, forage feeding,",
        factor=48,
    ),
)


@dataclass(frozen=True)
class Correction:
    """One row of the sheet."""

    kind: str
    lci: str
    new_name: str | None

    @property
    def renames(self) -> bool:
        return "name changed" in self.kind.lower()

    @property
    def deletes_flow(self) -> bool:
        return "flow deleted" in self.kind.lower()

    @property
    def changes_quantity(self) -> bool:
        return "quantity" in self.kind.lower()

    def validate(self) -> None:
        if not (self.renames or self.deletes_flow or self.changes_quantity):
            raise ValueError(f"unknown correction kind {self.kind!r} for {self.lci!r}")
        if self.renames and not self.new_name:
            raise ValueError(f"{self.kind!r} without a new name for {self.lci!r}")


def _cell(value: object) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def read_corrections(xlsx: Path) -> tuple[Correction, ...]:
    """Rows below the ``Correction made`` header of the first sheet."""
    import openpyxl

    sheet = openpyxl.load_workbook(xlsx, read_only=True, data_only=True).worksheets[0]
    out: list[Correction] = []
    started = False
    for row in sheet.iter_rows(values_only=True):
        cells = [_cell(v) for v in row]
        if not started:
            if HEADER_CELL in cells:
                started = True
                first = cells.index(HEADER_CELL)
            continue
        kind, lci, new_name = [*cells[first : first + 3], None, None, None][:3]
        if kind is None and lci is None:
            continue
        if kind is None or lci is None:
            raise ValueError(f"incomplete correction row: {row!r}")
        correction = Correction(kind, lci, new_name)
        correction.validate()
        out.append(correction)
    if not started:
        raise ValueError(f"no {HEADER_CELL!r} header in {xlsx}")
    return tuple(out)


def _comment(line: str) -> str:
    """Comment field of an exchange row, without SimaPro's ``\x7f`` line-break
    marker (the real export ends single-line comments with one)."""
    return line.rsplit(";", 1)[-1].strip("\x7f ")


@dataclass(frozen=True)
class _Plan:
    """What to do in the export, resolved against the names it defines."""

    renames: dict[str, str]
    delete_in: frozenset[str]
    scale_in: dict[str, QuantityDetail]
    status: dict[str, str]
    pending: tuple[str, ...]


def _plan(
    corrections: Sequence[Correction],
    defined: dict[str, str],
    details: Sequence[QuantityDetail],
) -> _Plan:
    """``defined`` maps the lower-cased name of every product to its spelling
    in the export (the sheet and the export differ by case on one LCI)."""
    renames: dict[str, str] = {}
    delete_in: set[str] = set()
    status: dict[str, str] = {}
    pending: list[str] = []
    scale_in: dict[str, QuantityDetail] = {}
    detail_by_lci = {d.lci.lower(): d for d in details}
    for c in corrections:
        c.validate()
        old = defined.get(c.lci.lower())
        new = defined.get(c.new_name.lower()) if c.new_name else None
        if c.changes_quantity:
            detail = detail_by_lci.get(c.lci.lower())
            if not old:
                status[c.lci] = "not found"
            elif detail is None:
                status[c.lci] = PENDING_STATUS
                pending.append(c.lci)
            else:
                status[c.lci] = "already applied"  # raised to "applied" by the counts
                scale_in[old] = detail
            continue
        if old and new and c.renames:
            raise ValueError(f"cannot rename {c.lci!r}: {c.new_name!r} is already defined")
        if c.renames and old:
            renames[old] = c.new_name
            status[c.lci] = "applied"
        elif c.renames and new:
            status[c.lci] = "already applied"
        elif not c.renames and old:
            status[c.lci] = "applied"
        else:
            status[c.lci] = "not found"
            continue
        if c.deletes_flow:
            delete_in.add(c.new_name if c.renames else old)
    return _Plan(renames, frozenset(delete_in), scale_in, status, tuple(pending))


def _defined_names(lines: Sequence[str]) -> dict[str, str]:
    defined: dict[str, str] = {}
    for start, end, kind in _derive.iter_blocks(lines):
        if kind == "Process":
            for name in _derive.parse_block(kind, lines[start + 1 : end]).product_names():
                defined[name.lower()] = name
    return defined


def _scaled(line: str, detail: QuantityDetail) -> str | None:
    """The exchange row with its amount multiplied, as SimaPro exports a
    formula (no uncertainty); ``None`` when the row is not concerned or is
    already corrected."""
    fields = line.split(";")
    if not fields[0].startswith(detail.flow_prefix) or len(fields) < 8:
        return None
    if fields[2].endswith(detail.suffix):
        return None
    return ";".join(
        [*fields[:2], fields[2] + detail.suffix, "Undefined", "0", "0", "0", *fields[7:]]
    )


def _correct_block(block, plan: _Plan, counts: dict[str, dict[str, int]]):
    """Return the corrected block (the same object when nothing applies)."""
    changes = {}
    names_after = {plan.renames.get(n, n) for n in block.product_names()}
    drop_here = sorted(names_after & plan.delete_in)
    scale = next((plan.scale_in[n] for n in block.product_names() if n in plan.scale_in), None)
    for sec in block.sections:
        if not sec.content:
            continue
        is_product = sec.header in _derive.PRODUCT_SECTIONS
        if not is_product and sec.header not in _derive.REFERENCE_SECTIONS:
            continue
        content: list[str] = []
        for line in sec.content:
            if not is_product and drop_here and _comment(line) == DELETED_FLOW_COMMENT:
                counts[drop_here[0]]["flows_deleted"] += 1
                continue
            if not is_product and scale is not None:
                if line.split(";", 1)[0].startswith(scale.flow_prefix):
                    counts[scale.lci.lower()]["flows_matched"] += 1
                scaled = _scaled(line, scale)
                if scaled is not None:
                    counts[scale.lci.lower()]["amounts_changed"] += 1
                    line = scaled
            name = _derive._first_field(line)
            new = plan.renames.get(name)
            if new is not None:
                key = "definitions_renamed" if is_product else "references_renamed"
                counts[new][key] += 1
                line = new + line[len(name) :]
            content.append(line)
        if content != list(sec.content):
            changes[sec.header] = sec.with_content(content)
    return block.replace(changes) if changes else block


def _count_key(c: Correction) -> str:
    return c.lci.lower() if c.changes_quantity else (c.new_name or c.lci)


def apply_corrections(
    src: Path,
    out: Path,
    corrections: Sequence[Correction],
    details: Sequence[QuantityDetail] = QUANTITY_DETAILS,
) -> dict:
    """Write ``src`` with ``corrections`` applied to ``out`` (may be ``src``)."""
    lines = _derive._read_lines(src)
    plan = _plan(corrections, _defined_names(lines), details)
    zero = {
        "definitions_renamed": 0,
        "references_renamed": 0,
        "flows_deleted": 0,
        "amounts_changed": 0,
        "flows_matched": 0,
    }
    counts: dict[str, dict[str, int]] = {_count_key(c): dict(zero) for c in corrections}
    out_lines: list[str] = []
    cursor = 0
    for start, end, kind in _derive.iter_blocks(lines):
        out_lines.extend(lines[cursor:start])
        if kind == "Process":
            block = _derive.parse_block(kind, lines[start + 1 : end])
            out_lines.extend(_derive.serialize_block(_correct_block(block, plan, counts)))
        else:
            out_lines.extend(lines[start : end + 1])
        cursor = end + 1
    out_lines.extend(lines[cursor:])

    rows = []
    for c in corrections:
        n = counts[_count_key(c)]
        matched = n.pop("flows_matched")
        status = plan.status[c.lci]
        if c.changes_quantity and status == "already applied":
            if matched == 0:
                status = "flow to change not found"
            elif n["amounts_changed"]:
                status = "applied"
        if c.deletes_flow and status == "applied" and n["flows_deleted"] == 0:
            status = "renamed, flow to delete not found"
        elif c.deletes_flow and status == "already applied" and n["flows_deleted"]:
            status = "applied"
        rows.append({"lci": c.lci, "kind": c.kind, "status": status, **n})
    ok = all(r["status"] in ("applied", "already applied", PENDING_STATUS) for r in rows)

    tmp = out.with_name(out.name + ".tmp")
    tmp.write_bytes(_derive.EOL.join(out_lines).encode(_derive.ENCODING))
    os.replace(tmp, out)
    return {
        "src": str(src),
        "out": str(out),
        "corrections": rows,
        "pending": list(plan.pending),
        "ok": ok,
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("xlsx", type=Path, help="the correction sheet")
    ap.add_argument("--csv", type=Path, action="append", help="export to correct in place")
    ap.add_argument("--report", type=Path)
    args = ap.parse_args(argv)
    if not args.xlsx.exists():
        ap.error(f"{args.xlsx} does not exist")
    targets = args.csv
    if not targets:
        paths = _derive._default_paths()
        targets = [paths.agb40_w_ei_csv, paths.agribalyse_csv]
    missing = [str(p) for p in targets if not p.exists()]
    if missing:
        ap.error(f"export not found: {', '.join(missing)}")
    corrections = read_corrections(args.xlsx)
    reports = [apply_corrections(path, path, corrections) for path in targets]
    if args.report:
        args.report.write_text(json.dumps(reports, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(reports, indent=1, ensure_ascii=False))
    return 0 if all(r["ok"] for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
