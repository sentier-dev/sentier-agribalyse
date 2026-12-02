"""One-time bootstrap: import ecoinvent 3.11 cutoff into a bw2data project.

Run with the ``[bootstrap]`` extra installed and ecoinvent credentials in
``.env`` (see BOOTSTRAP.md §1-2). Downloads the release (several GB) and
populates the ``dds-bootstrap-40`` project, including the LCIA method pack.
Prints the project's ``databases.db`` path for the snapshot CLIs.

Everything runs inside ``main()`` under a ``__main__`` guard, and the import
is single-process (``use_mp=False``). bw2io defaults to multiprocessing; with
the ``spawn`` start method (Windows, macOS) every worker re-imports the main
module, so any module-level work would re-run the import recursively.
"""

import os

import bw2data as bd
import bw2io as bi
from dotenv import load_dotenv

PROJECT = "dds-bootstrap-40"
VERSION = "3.11"
SYSTEM_MODEL = "cutoff"


def main() -> None:
    load_dotenv()

    bd.projects.set_current(PROJECT)
    db_name = f"ecoinvent-{VERSION}-{SYSTEM_MODEL}"
    if db_name in bd.databases:
        print(f"{db_name} already imported into project {PROJECT!r}")
    else:
        bi.import_ecoinvent_release(
            version=VERSION,
            system_model=SYSTEM_MODEL,
            username=os.environ["ECOINVENT_USERNAME"],
            password=os.environ["ECOINVENT_PASSWORD"],
            use_mp=False,
        )
        print(f"imported {db_name}")

    print("databases:", sorted(bd.databases))
    print("project dir:", bd.projects.dir)
    print("sqlite:", os.path.join(bd.projects.dir, "lci", "databases.db"))


if __name__ == "__main__":
    main()
