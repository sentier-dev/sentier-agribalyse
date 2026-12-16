"""``dds-compare-bafu-background``: Agribalyse on ecoinvent vs on BAFU.

Reads the Brightway export of ``dds-build-bw-package`` (your ecoinvent, linked
to Agribalyse), ADEME's two AGB x BAFU mapping workbooks, and BAFU-2026 from
sentier-inventory (through ``sentier-brightway``). Writes
``dashboard/<version>/bafu_background/``: one workbook and parquet tables.
The outputs hold ecoinvent-derived scores and are gitignored.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import ClassVar

import pandas as pd

from bafu_background import (
    AgbSystem,
    BafuComparison,
    BafuSource,
    BiosphereBridgeFetcher,
    ComparisonReport,
    DashboardData,
    EfFactorTable,
    KeepList,
    LineResolver,
    MappingLine,
    MappingWorkbookReader,
    UnitFactor,
)
from cli._base import BaseCli
from matching.ecoinvent_catalog import EcoinventCatalog
from matching.simapro_form_resolver import SimaproFormResolver


class CompareBafuBackgroundCli(BaseCli):
    PROG: ClassVar[str] = "cli.compare_bafu_background"
    DESCRIPTION: ClassVar[str] = (
        "Score Agribalyse on the BAFU background through ADEME's mappings and compare "
        "with the ecoinvent background."
    )

    @classmethod
    def parser(cls) -> argparse.ArgumentParser:
        p = super().parser()
        p.add_argument(
            "--mapping",
            type=Path,
            default=None,
            help="ADEME workbook 'Mapping complete AGB x BAFU' (one file, all lines).",
        )
        p.add_argument(
            "--non-agri",
            type=Path,
            default=None,
            help="Earlier layout: workbook 'Mapping AGB x BAFU excluding agricultural "
            "products' (with --agri, instead of --mapping).",
        )
        p.add_argument(
            "--agri",
            type=Path,
            default=None,
            help="Earlier layout: workbook 'Mapping AGB x BAFU agricultural products'.",
        )
        p.add_argument(
            "--keep-list",
            type=Path,
            default=None,
            help="ADEME workbook 'AGB4.0 datasets to keep' (default: every dataset).",
        )
        p.add_argument(
            "--bafu-data-root",
            type=Path,
            default=None,
            help="Folder holding local checkouts of the Sentier data repositories "
            "(default: download the files pinned by sentier-brightway).",
        )
        p.add_argument(
            "--out",
            type=Path,
            default=None,
            help="Output folder (default: dashboard/<version>/bafu_background).",
        )
        return p

    def execute(self, args: argparse.Namespace) -> None:
        paths, release = self.settings.paths, self.settings.release
        foreground = release.bw_project_name.removesuffix("-ef31")
        out_dir = args.out or paths.dashboard / "bafu_background"
        work = paths.cache / "bafu_background"

        system = AgbSystem.load(paths.bw_package, foreground_database=foreground)
        bafu = BafuSource(files_dir=work / "bafu_files", data_root=args.bafu_data_root)
        categories = bafu.categories()
        bafu_scores = bafu.scores()
        bridge = BiosphereBridgeFetcher(path=work / "ecoinvent-biosphere__ef-3.1.json").load()
        factors = EfFactorTable.build(
            pd.read_parquet(paths.bw_package / "metadata" / "biosphere.parquet"),
            bridge,
            bafu.factors(),
        )

        catalog = EcoinventCatalog.load(paths.registry_ecoinvent_catalog)
        ei_db = next(db for db in catalog.db_names if db != foreground)
        form = SimaproFormResolver(catalog=catalog, ei_db=ei_db)
        resolver = LineResolver(
            activities=system.activities,
            bafu_processes=bafu_scores[["code", "name", "location", "unit"]],
            foreground_database=foreground,
            ademe_targets=pd.read_parquet(paths.registry_ademe_technosphere_targets),
            simapro_resolver=lambda name: self._ref(form, name),
            unit_factor=UnitFactor(),
        )
        lines = resolver.resolve(self._mapping_lines(args))

        keep = KeepList(activities=system.activities, foreground_database=foreground)
        if args.keep_list:
            kept, missing = keep.read(args.keep_list)
        else:
            kept, missing = keep.everything(), []

        comparison = BafuComparison(
            system=system,
            categories=categories,
            factors=factors.matrix(system.bioflow_ids, [c.method_id for c in categories]),
            bafu_scores=bafu_scores,
        )
        result = comparison.run(lines, kept["position"].to_numpy())
        result.products.insert(5, "simapro_category", kept["simapro_category"].to_numpy())
        context = {
            "agribalyse_version": release.version,
            "ecoinvent_version": release.ecoinvent_version,
            "mapping_workbooks": [
                p.name for p in (args.mapping, args.non_agri, args.agri) if p is not None
            ],
            "keep_list": args.keep_list.name if args.keep_list else "all Agribalyse datasets",
            "keep_list_rows_not_found": len(missing),
            "bafu_sources": bafu.pins(),
            "ef_flow_coverage": factors.coverage().to_dict(orient="records"),
        }
        report = ComparisonReport(result=result, categories=categories, context=context)
        path = report.write(out_dir, lines)
        data_path = DashboardData(report=report).write(out_dir)
        print(f"lines: {result.lines['status'].value_counts().to_dict()}")
        print(f"checks: {result.checks}")
        print(report.product_summary().round(3).to_string(index=False))
        print(f"wrote {path}")
        print(f"wrote {data_path}")

    @staticmethod
    def _mapping_lines(args: argparse.Namespace) -> tuple[MappingLine, ...]:
        if args.mapping is not None:
            if args.non_agri is not None or args.agri is not None:
                raise SystemExit("give --mapping, or --non-agri with --agri, not both")
            return MappingWorkbookReader(args.mapping).read_complete()
        if args.non_agri is None or args.agri is None:
            raise SystemExit("give --mapping, or both --non-agri and --agri")
        return (
            MappingWorkbookReader(args.non_agri).read_non_agri()
            + MappingWorkbookReader(args.agri).read_agri()
        )

    @staticmethod
    def _ref(form: SimaproFormResolver, name: str) -> tuple[str, str] | None:
        hit = form.resolve(name)
        return None if hit is None else (hit.db, hit.code)


def main() -> int:
    return CompareBafuBackgroundCli().run()


if __name__ == "__main__":
    sys.exit(main())
