from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = ("data", "backtester", "exchange", "bots", "research")


@pytest.mark.parametrize("component", COMPONENTS)
def test_component_directory_exists(component):
    directory = ROOT / component
    assert directory.is_dir(), f"Missing component directory: {component}/"


@pytest.mark.parametrize("component", COMPONENTS)
def test_component_readme_is_present_and_nonempty(component):
    readme = ROOT / component / "README.md"
    assert readme.is_file(), f"Missing component README: {component}/README.md"
    assert readme.read_text(encoding="utf-8").strip(), f"Empty component README: {readme}"


def test_root_validation_log_is_present_and_nonempty():
    validation = ROOT / "VALIDATION.md"
    assert validation.is_file(), "Missing root VALIDATION.md"
    assert validation.read_text(encoding="utf-8").strip(), "Root VALIDATION.md is empty"
ROOT = Path(__file__).resolve().parent.parent


def test_required_governance_files_exist():
    required = [
        ROOT / "VALIDATION.md",
        ROOT / "requirements.txt",
        ROOT / ".gitignore",
        ROOT / ".github" / "CODEOWNERS",
        ROOT / ".github" / "pull_request_template.md",
        ROOT / ".github" / "workflows" / "ci.yml",
    ]
    for path in required:
        assert path.exists(), f"Missing required file: {path}"
        assert path.stat().st_size > 0, f"Required file is empty: {path}"
