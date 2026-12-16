"""The ``pardiso`` extra installs on every platform, pypardiso only where Intel's mkl exists.

pypardiso depends on ``mkl``, published for Linux x86_64 and Windows x86_64 only.
Without a platform marker ``uv sync --extra pardiso`` (the documented install) cannot
resolve on Apple Silicon, although every scoring command runs on scipy without it.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"

LINUX_X86 = {"sys_platform": "linux", "platform_machine": "x86_64"}
WINDOWS_X86 = {"sys_platform": "win32", "platform_machine": "AMD64"}
APPLE_SILICON = {"sys_platform": "darwin", "platform_machine": "arm64"}
INTEL_MAC = {"sys_platform": "darwin", "platform_machine": "x86_64"}
LINUX_ARM = {"sys_platform": "linux", "platform_machine": "aarch64"}


@pytest.fixture(scope="module")
def pypardiso() -> Requirement:
    extras = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"][
        "optional-dependencies"
    ]
    requirements = [Requirement(line) for line in extras["pardiso"]]
    assert [r.name for r in requirements] == ["pypardiso"]
    return requirements[0]


@pytest.mark.parametrize("environment", [LINUX_X86, WINDOWS_X86])
def test_pypardiso_is_installed_where_mkl_is_published(pypardiso, environment):
    assert pypardiso.marker is not None
    assert pypardiso.marker.evaluate(environment)


@pytest.mark.parametrize("environment", [APPLE_SILICON, INTEL_MAC, LINUX_ARM])
def test_pypardiso_is_skipped_where_mkl_is_not_published(pypardiso, environment):
    assert pypardiso.marker is not None
    assert not pypardiso.marker.evaluate(environment)
