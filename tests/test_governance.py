from pathlib import Path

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
