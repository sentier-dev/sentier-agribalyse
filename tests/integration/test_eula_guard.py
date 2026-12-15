"""The ecoinvent EULA pre-commit guard (``.githooks/pre-commit``) and ``.gitignore``.

Each test builds a throwaway git repository, stages paths, runs the hook and
checks that it refuses or allows the commit. Covers every path class the hook
names, for both Agribalyse releases and with or without a release folder
(``registry/4.0/...``), the paths it must leave alone (the tracked
elementary-flow list, the stripped Agribalyse archives, code whose file name
contains ``bw_package``), renames, non-ASCII names, deletions and the first
commit of a repository, and the content check of the stripped archives: no
``Copied from`` or ``Adapted from Ecoinvent`` process block may be left inside
one. ``TestRangeMode`` runs the same hook as CI does over a pull request
(``--range <base> <head>``). The last class checks ``.gitignore`` around the
Agribalyse CSV variants and the run folders of both releases.
"""

from __future__ import annotations

import lzma
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOK = REPO_ROOT / ".githooks" / "pre-commit"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        shutil.which("git") is None or shutil.which("bash") is None,
        reason="the guard test needs git and bash",
    ),
]

# Git with no user or system config, so core.quotePath and friends are at
# their defaults whatever the machine running the tests has set. Inherited
# GIT_* variables are dropped: git exports GIT_DIR and GIT_INDEX_FILE to a
# hook, and a test started from one would then write to the real repository.
_ENV = {
    **{key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "guard-test",
    "GIT_AUTHOR_EMAIL": "guard-test@example.invalid",
    "GIT_COMMITTER_NAME": "guard-test",
    "GIT_COMMITTER_EMAIL": "guard-test@example.invalid",
}

REFUSED = [
    # Licensed snapshots. A suffixed copy holds the same data.
    "source/ecoinvent-3.9.1-cutoff-exchanges.parquet",
    "source/ecoinvent-3.9.1-cutoff-exchanges.parquet.bak",
    "source/ecoinvent-3.9.1-cutoff-activities.json",
    "source/ecoinvent-3.9.1-cutoff-activities.json.bak",
    "source/ef-v31-methods.json",
    "source/ef-v31-methods.json.orig",
    # The regenerated elementary-flow snapshot: refused until the ODbL reading
    # is confirmed.
    "source/ecoinvent-3.9.1-biosphere-flows.json",
    # The same snapshots of the ecoinvent version Agribalyse 4.0 uses, and the
    # EF methods file under its versioned name.
    "source/ecoinvent-3.11-cutoff-exchanges.parquet",
    "source/ecoinvent-3.11-cutoff-exchanges.parquet.bak",
    "source/ecoinvent-3.11-cutoff-activities.json",
    "source/ecoinvent-3.11-biosphere-flows.json",
    "source/ecoinvent-3.11-ef-v31-methods.json",
    "source/ecoinvent-3.9.1-ef-v31-methods.json.orig",
    # A SimaPro export: ADEME's full one embeds ecoinvent inventories. Refused
    # under source/ at any depth, compressed or suffixed, and by its own name
    # anywhere.
    "source/AGB32_final.CSV",
    "source/another_export.CSV",
    "source/export.csv",
    "source/AGB32_final.CSV.xz",
    "source/AGB32_final.CSV.gz",
    "source/another_export.csv.bak",
    "source/another_export.Csv",
    "source/another_export.CSV~",
    "source/sub/another_export.csv",
    "source/sub/AGB32_final.CSV",
    "source/AGB32_final.zip",
    "AGB32_final.CSV",
    "notes/AGB32_final.CSV.xz",
    "notes/agb32_final.zip",
    # ADEME's 4.0 exports: AGB40_WO_EI embeds ecoinvent inventories,
    # AGB40_W_EI the whole ecoinvent background.
    "source/AGB40_WO_EI.CSV",
    "source/AGB40_W_EI.CSV",
    "source/AGB40_W_EI.CSV.xz",
    "AGB40_WO_EI.CSV",
    "notes/agb40_w_ei.zip",
    # The stripped archives are excepted by their exact paths only.
    "source/AGB32_ecoinvent_free.CSV.xz.bak",
    "source/sub/AGB32_ecoinvent_free.CSV.xz",
    "source/AGB40_ecoinvent_free.CSV.xz.bak",
    "source/sub/AGB40_ecoinvent_free.CSV.xz",
    # Registry outputs with CFs or the dataset list.
    "registry/method_cfs/ecoinvent-3.9.1__EF%20v3.1__acidification__x/cfs.parquet",
    "registry/method_cfs/another-slug/regional_cfs.parquet",
    "registry/cf_comparison_join.parquet",
    "registry/ecoinvent_catalog.parquet",
    "registry/activity_catalog.parquet",
    # The same in the run folder of each release, which is where a run
    # writes them, and the 4.0 technosphere targets.
    "registry/4.0/method_cfs/ecoinvent-3.11__EF%20v3.1__acidification__x/cfs.parquet",
    "registry/3.2/method_cfs/another-slug/regional_cfs.parquet",
    "registry/4.0/cf_comparison_join.parquet",
    "registry/3.2/ecoinvent_catalog.parquet",
    "registry/4.0/activity_catalog.parquet",
    "registry/4.0/ademe_technosphere_targets.parquet",
    # Caches.
    "cache/scoring_packages/abc123/technosphere.csr.npz",
    "cache/linked_cache.pkl",
    "cache/importer_cache.pkl",
    "cache/4.0/scoring_packages/abc123/biosphere.csr.npz",
    "cache/3.2/linked_cache.pkl",
    # Dashboard and review outputs with registry CFs.
    "dashboard/cf_comparison.csv",
    "dashboard/decomp/1000.json",
    "dashboard/product_reasons.json",
    "to_review/cf_comparison/acidification.parquet",
    "dashboard/4.0/cf_comparison.csv",
    "dashboard/3.2/decomp/1000.json",
    "dashboard/4.0/product_reasons.json",
    "to_review/4.0/cf_comparison/acidification.parquet",
    # Brightway export and scoring-package matrices, wherever they land.
    "bw_package/inventory/datapackage.json",
    "bw_package/4.0/inventory/datapackage.json",
    "export/bw_package/inventory/datapackage.json",
    "bw_package.zip",
    "out/bw_package.tar.gz",
    "agb-export/inventory/technosphere.data.npy",
    "agb-export/inventory/technosphere.flip.npy",
    "agb-export/inventory/biosphere.indices.npy",
    "agb-export/methods/x/characterization.data.npy",
    "elsewhere/abc123/biosphere.csr.npz",
    # Non-ASCII names, which git quotes in its default output.
    "bw_package/métadonnées.json",
    "cache/résultats.pkl",
]

ALLOWED = [
    # The tracked elementary-flow list: ODbL Data Glossary content.
    "source/biosphere3-flows.json",
    # The Agribalyse export that ships: the stripped archive and its manifest.
    "source/AGB32_ecoinvent_free.CSV.xz",
    "source/agribalyse-3.2-stripped-ecoinvent-processes.json",
    "source/AGB40_ecoinvent_free.CSV.xz",
    "source/agribalyse-4.0-stripped-ecoinvent-processes.json",
    # Registry files without ecoinvent amounts or ecoinvent-LCIA CFs.
    "registry/method_cfs/_index.json",
    "registry/cf_comparison_by_code.parquet",
    "registry/mappings_biosphere.parquet",
    "registry/registry.meta.json",
    "registry/4.0/method_cfs/_index.json",
    "registry/3.2/cf_comparison_by_code.parquet",
    # Tracked dashboard files and product-level backtest results.
    "dashboard/backtest_pass1.csv",
    "dashboard/backtest_dashboard.html",
    "dashboard/outlier_reasons.json",
    "dashboard/backtest/scores.parquet",
    "dashboard/3.2/backtest_dashboard.html",
    "dashboard/4.0/backtest_dashboard.html",
    "dashboard/3.2/outlier_reasons.json",
    "dashboard/4.0/backtest/scores.parquet",
    # Code and prose whose name contains bw_package, or is bw_package.
    "src/cli/build_bw_package.py",
    "tests/unit/bw_export/test_build_bw_package_cli.py",
    "src/bw_export/bw_package.py",
    "site/bw_package.md",
    # A CSV that is not under source/.
    "tests/fixtures/export.csv",
    "README.md",
    "notes/données.md",
]


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=repo, env=_ENV, check=True, capture_output=True, text=True
    )


#: The stripped archives that ship, one per Agribalyse release.
ARCHIVES = ["source/AGB32_ecoinvent_free.CSV.xz", "source/AGB40_ecoinvent_free.CSV.xz"]


def _archive(product: str, *, section: str = "Products", inputs: str = "") -> bytes:
    """A one-process SimaPro export, xz-compressed as the shipped archive is."""
    text = (
        "{SimaPro 9.6.0.1}\r\n\r\nProcess\r\n\r\n"
        "Type\r\nUnit process\r\n\r\n"
        f"{section}\r\n{product};kg;1;100;not defined;Cat;\r\n\r\n"
        f"Materials/fuels\r\n{inputs}\r\n\r\n"
        "End\r\n\r\n"
    )
    return lzma.compress(text.encode("latin-1"), format=lzma.FORMAT_XZ)


CLEAN_ARCHIVE = _archive("Wheat flour {FR}| production | Cut-off, U")


def _placeholder(rel: str) -> bytes:
    """What a staged path holds: a clean archive for a stripped archive,
    because the guard opens those, and a line of text for every other."""
    return CLEAN_ARCHIVE if rel in ARCHIVES else f"placeholder for {rel}\n".encode()


def _stage(repo: Path, rel: str, *, force: bool = True, content: bytes | None = None) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_placeholder(rel) if content is None else content)
    _git(repo, "add", *(["-f"] if force else []), "--", rel)


def _run_hook(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(HOOK)],
        cwd=repo,
        env=_ENV,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "init")
    return tmp_path


@pytest.fixture
def ignoring_repo(repo: Path) -> Path:
    """A repository that carries this repository's ``.gitignore``."""
    shutil.copy(REPO_ROOT / ".gitignore", repo / ".gitignore")
    return repo


@pytest.mark.parametrize("path", REFUSED)
def test_refuses_licensed_path(repo: Path, path: str) -> None:
    _stage(repo, path)
    result = _run_hook(repo)
    assert result.returncode == 1, result.stderr
    assert path in result.stderr


@pytest.mark.parametrize("path", ALLOWED)
def test_allows_path(repo: Path, path: str) -> None:
    _stage(repo, path)
    result = _run_hook(repo)
    assert result.returncode == 0, result.stderr


def test_refuses_a_rename_onto_a_licensed_path(repo: Path) -> None:
    _stage(repo, "notes/methods.json")
    _git(repo, "commit", "-q", "--no-verify", "-m", "add notes")
    (repo / "source").mkdir()
    _git(repo, "mv", "notes/methods.json", "source/ef-v31-methods.json")
    # Make sure git reports a rename, not an add, so this exercises R.
    status = _git(repo, "diff", "--cached", "--name-status").stdout
    assert status.startswith("R"), status
    result = _run_hook(repo)
    assert result.returncode == 1, result.stderr
    assert "source/ef-v31-methods.json" in result.stderr


def test_refuses_a_modified_licensed_file(repo: Path) -> None:
    _stage(repo, "cache/linked_cache.pkl")
    _git(repo, "commit", "-q", "--no-verify", "-m", "slipped through")
    (repo / "cache" / "linked_cache.pkl").write_text("changed\n", encoding="utf-8")
    _git(repo, "add", "-f", "--", "cache/linked_cache.pkl")
    status = _git(repo, "diff", "--cached", "--name-status").stdout
    assert status.startswith("M"), status
    result = _run_hook(repo)
    assert result.returncode == 1, result.stderr
    assert "cache/linked_cache.pkl" in result.stderr


def test_refuses_a_licensed_path_that_changes_type(repo: Path) -> None:
    _stage(repo, "cache/linked_cache.pkl")
    _git(repo, "commit", "-q", "--no-verify", "-m", "slipped through")
    path = repo / "cache" / "linked_cache.pkl"
    path.unlink()
    path.symlink_to("elsewhere.pkl")
    _git(repo, "add", "-f", "--", "cache/linked_cache.pkl")
    status = _git(repo, "diff", "--cached", "--name-status").stdout
    assert status.startswith("T"), status
    result = _run_hook(repo)
    assert result.returncode == 1, result.stderr
    assert "cache/linked_cache.pkl" in result.stderr


def test_refuses_a_path_that_is_not_utf8_whatever_the_locale(repo: Path) -> None:
    # A Latin-1 name cannot be created on every file system, so the index
    # entry is written directly. Under a UTF-8 locale a regex match on such
    # bytes fails; the hook therefore matches bytes (LC_ALL=C).
    blob = subprocess.run(
        ["git", "hash-object", "-w", "--stdin"],
        cwd=repo,
        env=_ENV,
        input=b"x",
        check=True,
        capture_output=True,
    ).stdout.strip()
    subprocess.run(
        [
            b"git",
            b"update-index",
            b"--add",
            b"--cacheinfo",
            b"100644," + blob + b",cache/r\xe9sultats.pkl",
        ],
        cwd=repo,
        env=_ENV,
        check=True,
        capture_output=True,
    )
    result = subprocess.run(
        ["bash", str(HOOK)],
        cwd=repo,
        env={**_ENV, "LC_ALL": "en_US.UTF-8", "LANG": "en_US.UTF-8"},
        capture_output=True,
    )
    assert result.returncode == 1, result.stderr
    assert b"cache/r\xe9sultats.pkl" in result.stderr


def test_refuses_no_file_that_is_in_git(repo: Path) -> None:
    """Every tracked path of this repository passes the guard, so the guard
    never blocks an edit of a file that is meant to be in git."""
    if not (REPO_ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, env=_ENV, check=True, capture_output=True
    )
    tracked = [os.fsdecode(name) for name in listed.stdout.split(b"\0") if name]
    assert "README.md" in tracked
    for rel in tracked:
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_placeholder(rel))
    _git(repo, "add", "-f", "--", ".")
    result = _run_hook(repo)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("archive", ARCHIVES)
@pytest.mark.parametrize(
    ("section", "name"),
    [
        ("Products", "Steel {RER}| production | Cut-off, S - Copied from Ecoinvent U"),
        ("Products", "Banana {CO}| banana production | Cut-off, U - Adapted from Ecoinvent U"),
        ("Waste treatment", "Waste {CH}| treatment | Cut-off, S - adapted from ecoinvent U"),
    ],
)
def test_refuses_an_archive_that_still_holds_an_embedded_ecoinvent_block(
    repo: Path, archive: str, section: str, name: str
) -> None:
    _stage(repo, archive, content=_archive(name, section=section))
    result = _run_hook(repo)
    assert result.returncode == 1, result.stderr
    assert archive in result.stderr


@pytest.mark.parametrize("archive", ARCHIVES)
def test_an_input_line_naming_an_ecoinvent_dataset_is_not_a_block(repo: Path, archive: str) -> None:
    content = _archive(
        "Bread {FR}| baking | Cut-off, U",
        inputs="Wheat {FR}| market | Cut-off, U - Adapted from Ecoinvent U;kg;0,7;Undefined",
    )
    _stage(repo, archive, content=content)
    result = _run_hook(repo)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("archive", ARCHIVES)
def test_refuses_an_archive_that_is_not_xz(repo: Path, archive: str) -> None:
    _stage(repo, archive, content=b"x")
    assert _run_hook(repo).returncode != 0


def test_allows_deleting_a_licensed_file(repo: Path) -> None:
    _stage(repo, "bw_package/inventory/datapackage.json")
    _git(repo, "commit", "-q", "--no-verify", "-m", "slipped through")
    _git(repo, "rm", "-q", "bw_package/inventory/datapackage.json")
    result = _run_hook(repo)
    assert result.returncode == 0, result.stderr


def test_allows_an_empty_index(repo: Path) -> None:
    result = _run_hook(repo)
    assert result.returncode == 0, result.stderr


def test_refuses_on_the_first_commit(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    _stage(tmp_path, "cache/linked_cache.pkl")
    result = _run_hook(tmp_path)
    assert result.returncode == 1, result.stderr


@pytest.mark.parametrize("archive", ARCHIVES)
def test_the_stripped_archive_does_not_end_the_check(repo: Path, archive: str) -> None:
    # Paths are checked in git's order: the archive sorts before the two
    # refused paths below, and the check must go on after it.
    _stage(repo, archive)
    _stage(repo, "source/ef-v31-methods.json")
    _stage(repo, "tests/x.csr.npz")
    result = _run_hook(repo)
    assert result.returncode == 1, result.stderr
    assert "source/ef-v31-methods.json" in result.stderr
    assert "tests/x.csr.npz" in result.stderr
    assert "ecoinvent_free" not in result.stderr


def test_lists_only_the_licensed_paths(repo: Path) -> None:
    _stage(repo, "README.md")
    _stage(repo, "dashboard/cf_comparison.csv")
    result = _run_hook(repo)
    assert result.returncode == 1, result.stderr
    assert "dashboard/cf_comparison.csv" in result.stderr
    assert "README.md" not in result.stderr


def test_git_commit_runs_the_guard(repo: Path) -> None:
    _stage(repo, "export/bw_package/inventory/datapackage.json")
    result = subprocess.run(
        ["git", "-c", f"core.hooksPath={HOOK.parent}", "commit", "-q", "-m", "export"],
        cwd=repo,
        env=_ENV,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode != 0, result.stderr
    assert "ecoinvent EULA guard" in result.stderr


@pytest.mark.parametrize(
    ("archive", "manifest"),
    [
        (
            "source/AGB32_ecoinvent_free.CSV.xz",
            "source/agribalyse-3.2-stripped-ecoinvent-processes.json",
        ),
        (
            "source/AGB40_ecoinvent_free.CSV.xz",
            "source/agribalyse-4.0-stripped-ecoinvent-processes.json",
        ),
    ],
)
def test_the_stripped_archive_and_its_manifest_need_no_force(
    ignoring_repo: Path, archive: str, manifest: str
) -> None:
    _stage(ignoring_repo, archive, force=False)
    _stage(ignoring_repo, manifest, force=False)
    result = _run_hook(ignoring_repo)
    assert result.returncode == 0, result.stderr


class TestGitignore:
    @pytest.mark.parametrize(
        "path",
        [
            "source/AGB32_final.CSV.xz",
            "source/another_export.csv.bak",
            "source/export.csv",
            "source/sub/another_export.csv",
            "source/AGB32_final.zip",
            "AGB32_final.CSV",
            "notes/agb32_final.zip",
            "source/AGB40_W_EI.CSV.xz",
            "notes/AGB40_WO_EI.zip",
            "source/ecoinvent-3.9.1-cutoff-exchanges.parquet",
            "source/ecoinvent-3.9.1-cutoff-activities.json",
            "source/ef-v31-methods.json",
            "source/ecoinvent-3.11-ef-v31-methods.json",
            "registry/4.0/method_cfs/any-slug/cfs.parquet",
            "registry/3.2/activity_catalog.parquet",
            "registry/4.0/ademe_technosphere_targets.parquet",
            "cache/4.0/linked_cache.pkl",
            "dashboard/3.2/cf_comparison.csv",
            "dashboard/4.0/decomp/1000.json",
            "to_review/4.0/cf_comparison/acidification.parquet",
            "bw_package/4.0/inventory/datapackage.json",
        ],
    )
    def test_licensed_outputs_are_ignored(self, ignoring_repo: Path, path: str) -> None:
        result = subprocess.run(["git", "check-ignore", "-q", path], cwd=ignoring_repo, env=_ENV)

        assert result.returncode == 0

    @pytest.mark.parametrize(
        "name",
        [
            "AGB40_WO_EI.CSV",
            "AGB40_W_EI.CSV",
            "AGB32_final.CSV",
            "another_export.CSV",
            "harmonised-flows-simple.json.gz",
        ],
    )
    def test_local_only_inputs_are_ignored(self, ignoring_repo: Path, name: str) -> None:
        result = subprocess.run(
            ["git", "check-ignore", "-q", f"source/{name}"], cwd=ignoring_repo, env=_ENV
        )

        assert result.returncode == 0

    @pytest.mark.parametrize(
        "path",
        [
            "dashboard/3.2/backtest_pass1.csv",
            "dashboard/4.0/run_report.json",
            "dashboard/3.2/cf_comparison.csv",
            "registry/4.0/registry.meta.json",
            "registry/3.2/mappings_biosphere.parquet",
            "registry/4.0/method_cfs/_index.json",
            "dashboard/4.0/emissions.csv",
            "dashboard/4.0/backtest/scores.parquet",
            "to_review/4.0/mappings_comparison.xlsx",
            "unlinked/3.2/biosphere_unlinked.xlsx",
            "unlinked/4.0/technosphere_unlinked.json",
            "cache/3.2/bootstrap-brightway/projects.db",
            "source/ecoinvent-3.11-cutoff-exchanges.parquet",
            "source/ecoinvent-3.11-cutoff-activities.json",
            "source/ecoinvent-3.11-biosphere-flows.json",
            "source/ef-v31-methods.json",
            "source/ecoinvent-3.11-ef-v31-methods.json",
            "source/agribalyse-4.0-parameter-overrides.csv",
            "bw_package/4.0/README.md",
        ],
    )
    def test_everything_a_run_writes_is_ignored(self, ignoring_repo: Path, path: str) -> None:
        result = subprocess.run(["git", "check-ignore", "-q", path], cwd=ignoring_repo, env=_ENV)

        assert result.returncode == 0, f"{path} would dirty the tree after a run"

    @pytest.mark.parametrize(
        "path",
        [
            "dashboard/3.2/backtest_dashboard.html",
            "dashboard/4.0/backtest_dashboard.html",
            "dashboard/3.2/outlier_reasons.json",
            "dashboard/react.min.js",
            "dashboard/.gitkeep",
            "to_review/.gitkeep",
            "unlinked/.gitkeep",
        ],
    )
    def test_shipped_dashboard_files_stay_tracked(self, ignoring_repo: Path, path: str) -> None:
        result = subprocess.run(["git", "check-ignore", "-q", path], cwd=ignoring_repo, env=_ENV)

        assert result.returncode == 1

    @pytest.mark.parametrize(
        "name",
        [
            "AGB40_ecoinvent_free.CSV.xz",
            "AGB32_ecoinvent_free.CSV.xz",
            "agribalyse-4.0-stripped-ecoinvent-processes.json",
            "agribalyse-3.2-stripped-ecoinvent-processes.json",
        ],
    )
    def test_shipped_files_are_not_ignored(self, ignoring_repo: Path, name: str) -> None:
        result = subprocess.run(
            ["git", "check-ignore", "-q", f"source/{name}"], cwd=ignoring_repo, env=_ENV
        )

        assert result.returncode == 1


class TestRangeMode:
    """``--range <base> <head>``: the check CI runs over what a pull request adds
    or changes, for a fork that never activated the hook. Same patterns, the
    paths of ``git diff <base>...<head>``, the archives as they are in <head>."""

    @staticmethod
    def _commit(repo: Path, rel: str, content: bytes | None = None) -> None:
        _stage(repo, rel, content=content)
        _git(repo, "commit", "-q", "--no-verify", "-m", f"add {rel}")

    @staticmethod
    def _run(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(HOOK), *args],
            cwd=repo,
            env=_ENV,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )

    def _branch(self, repo: Path) -> str:
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        _git(repo, "checkout", "-q", "-b", "contribution")
        return base

    @pytest.mark.parametrize("path", REFUSED)
    def test_refuses_a_licensed_path_the_change_adds(self, repo: Path, path: str) -> None:
        base = self._branch(repo)
        self._commit(repo, "README.md")
        self._commit(repo, path)
        result = self._run(repo, "--range", base, "HEAD")
        assert result.returncode == 1, result.stderr
        assert path in result.stderr
        assert "README.md" not in result.stderr
        assert "Remove them from the change" in result.stderr

    @pytest.mark.parametrize("path", ALLOWED)
    def test_allows_a_change_without_licensed_data(self, repo: Path, path: str) -> None:
        base = self._branch(repo)
        self._commit(repo, path)
        result = self._run(repo, "--range", base, "HEAD")
        assert result.returncode == 0, result.stderr

    def test_reads_the_range_not_the_index(self, repo: Path) -> None:
        """A licensed file staged but not committed is not part of the change."""
        base = self._branch(repo)
        self._commit(repo, "README.md")
        _stage(repo, "cache/linked_cache.pkl")
        assert self._run(repo, "--range", base, "HEAD").returncode == 0
        assert _run_hook(repo).returncode == 1

    def test_a_file_the_base_already_has_is_not_the_change(self, repo: Path) -> None:
        self._commit(repo, "bw_package/inventory/datapackage.json")
        base = self._branch(repo)
        self._commit(repo, "README.md")
        assert self._run(repo, "--range", base, "HEAD").returncode == 0

    def test_allows_a_change_that_deletes_a_licensed_file(self, repo: Path) -> None:
        self._commit(repo, "bw_package/inventory/datapackage.json")
        base = self._branch(repo)
        _git(repo, "rm", "-q", "bw_package/inventory/datapackage.json")
        _git(repo, "commit", "-q", "--no-verify", "-m", "remove it")
        assert self._run(repo, "--range", base, "HEAD").returncode == 0

    @pytest.mark.parametrize("archive", ARCHIVES)
    def test_reads_the_archive_as_it_is_in_head(self, repo: Path, archive: str) -> None:
        base = self._branch(repo)
        copied = _archive("Steel {RER}| production | Cut-off, S - Copied from Ecoinvent U")
        self._commit(repo, archive, content=copied)
        # The index and the working tree hold the clean archive: only <head> has the block.
        _stage(repo, archive, content=CLEAN_ARCHIVE)
        result = self._run(repo, "--range", base, "HEAD")
        assert result.returncode == 1, result.stderr
        assert archive in result.stderr
        self._commit(repo, archive, content=CLEAN_ARCHIVE)
        assert self._run(repo, "--range", base, "HEAD").returncode == 0

    @pytest.mark.parametrize("args", [["--range"], ["--range", "HEAD"], ["x"], ["a", "b", "c"]])
    def test_refuses_other_arguments(self, repo: Path, args: list[str]) -> None:
        assert self._run(repo, *args).returncode == 2

    def test_ci_runs_it_on_every_pull_request(self) -> None:
        workflow = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        assert "bash .githooks/pre-commit --range HEAD^1 HEAD" in workflow
        assert "fetch-depth: 2" in workflow
