"""Yayın işleri testlere bağlı olmalı; testler geliştiricinin gerçek dosyalarına yazmamalı."""

import re
from pathlib import Path

import pytest

from kasp.config_manager import get_config_manager
from kasp.data.database import UnitDatabase

ROOT = Path(__file__).resolve().parent
WORKFLOWS = ROOT / ".github" / "workflows"


def _jobs(name):
    """İş adı -> iş metni."""
    text = (WORKFLOWS / name).read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([\w-]+):\n", text, flags=re.M)[1:]
    return dict(zip(parts[::2], parts[1::2]))


@pytest.mark.parametrize("name", ["release.yml", "release-web.yml"])
def test_release_builds_wait_for_the_test_suite(name):
    jobs = _jobs(name)
    assert "uses: ./.github/workflows/ci.yml" in jobs.pop("tests")
    assert jobs
    for job in jobs.values():
        assert "needs: tests" in job


@pytest.mark.parametrize("name", ["ci.yml", "release.yml", "release-web.yml"])
def test_jobs_have_a_time_limit_and_use_locked_versions(name):
    for job in _jobs(name).values():
        if "uses: ./" in job:
            continue
        assert "timeout-minutes:" in job
        assert "-r requirements.txt -c requirements.lock.txt" in job


def test_tests_do_not_use_the_real_config_or_database():
    assert ROOT not in Path(get_config_manager().config_file).resolve().parents
    assert ROOT not in Path(UnitDatabase().db_name).resolve().parents
