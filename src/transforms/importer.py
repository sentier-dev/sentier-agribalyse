"""``SimaProImporter`` — wraps ``SimaProCsvParser`` with a pickle cache.

The parser itself lives in ``transforms/sp_csv_parser.py`` and uses
``bw_simapro_csv`` directly — bw2io is no longer imported here.
"""

from __future__ import annotations

import pickle
import time
from dataclasses import dataclass

from config import Settings
from core.logging import Logging, StepTimer
from transforms.agribalyse_csv_source import AgribalyseCsvSource
from transforms.sp_csv_parser import ParsedSimaProCsv, SimaProCsvParser
from transforms.stable_codes import StableCodeAssigner


@dataclass(frozen=True)
class SimaProImporter:
    """Read AGB SimaPro CSV. Caches the parsed object to a pickle for re-runs.

    The pickle records the stamp of the CSV it was parsed from
    (``AgribalyseCsvSource.stamp``: variant, file, size, content hash of the
    full export, or of the archive with the adapted recipes) and is reused
    only while the run reads that same input in that same state.
    """

    settings: Settings

    @property
    def _log(self):
        return Logging.get(__name__)

    def load(self) -> ParsedSimaProCsv:
        cache_path = self.settings.paths.importer_cache_pkl
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        source = AgribalyseCsvSource(settings=self.settings)
        stamp = source.stamp()
        if stamp is not None and source.follows_last_link:
            self._log.info(
                "Reading the CSV selected by the last link", variant=stamp[0], file=stamp[1]
            )
        if cache_path.exists():
            with StepTimer(self._log, "csv.load.cache_hit", path=cache_path.name):
                t0 = time.time()
                sp = pickle.loads(cache_path.read_bytes())
                if not hasattr(sp, "parameters"):
                    # Pre-parameter-extraction cache format: no way to serve
                    # ``dds-set-parameter`` / ``dds-list-parameters`` from it.
                    self._log.warning(
                        "csv.load.cache_stale",
                        reason="pickle lacks 'parameters' field; re-parsing",
                    )
                elif getattr(sp, "code_scheme", None) != StableCodeAssigner.SCHEME:
                    # Parsed before the codes were derived from content (or
                    # under another derivation): its random codes must not
                    # reach a build that expects the stable ones.
                    self._log.warning(
                        "csv.load.cache_stale",
                        reason="pickle holds codes of another scheme; re-parsing",
                    )
                elif stamp is None or getattr(sp, "csv_stamp", None) != stamp:
                    # Parsed from the other CSV, from an earlier state of this
                    # one or of the adapted recipes, or before the stamp was
                    # recorded.
                    self._log.warning(
                        "csv.load.cache_stale",
                        reason="pickle holds a parse of another CSV or of an earlier state; "
                        "re-parsing",
                        cached=getattr(sp, "csv_stamp", None),
                        current=stamp,
                    )
                else:
                    self._log.info(
                        "csv.load.cache_hit",
                        processes=len(sp.data),
                        elapsed_s=round(time.time() - t0, 2),
                    )
                    return sp

        csv = source.path()
        with StepTimer(
            self._log, "csv.load.parse", path=csv.name, size_mb=round(csv.stat().st_size / 1e6, 1)
        ):
            sp = SimaProCsvParser(
                csv_path=csv,
                database_name=self.settings.resolved_agribalyse_db_name,
            ).parse()
        sp.csv_stamp = stamp
        cache_path.write_bytes(pickle.dumps(sp))
        self._log.info("csv.cache.written", path=cache_path.name)
        return sp
