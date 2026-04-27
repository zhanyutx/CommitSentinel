from __future__ import annotations

from pathlib import Path

import pytest

from commitsentinel.diff.parser import build_diff_context, parse_diff_text
from commitsentinel.errors import DiffSourceError


def test_parse_diff_text_truncates_raw_diff_and_loads_new_content(tmp_path: Path) -> None:
    file_path = tmp_path / "sample.py"
    file_path.write_text("value = 1\nprint(value)\n")

    raw_diff = "\n".join(
        [
            "diff --git a/sample.py b/sample.py",
            "--- a/sample.py",
            "+++ b/sample.py",
            "@@ -0,0 +1,2 @@",
            "+value = 1",
            "+print(value)",
        ]
    )

    diff_context = parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="patch",
        max_diff_lines=4,
    )

    assert diff_context.truncated is True
    assert len(diff_context.raw_diff.splitlines()) == 6
    assert len(diff_context.review_diff.splitlines()) == 4
    assert diff_context.total_diff_lines == 6
    assert diff_context.review_diff_lines == 4
    assert "Local analyzers still received the full diff" in diff_context.warnings[0]
    assert diff_context.total_additions == 2
    assert diff_context.changed_files[0].path == "sample.py"
    assert diff_context.changed_files[0].added_line_numbers == [1, 2]
    assert diff_context.changed_files[0].full_new_content == "value = 1\nprint(value)\n"


def test_build_diff_context_requires_exactly_one_source(tmp_path: Path) -> None:
    with pytest.raises(DiffSourceError):
        build_diff_context(project_root=tmp_path)

    with pytest.raises(DiffSourceError):
        build_diff_context(project_root=tmp_path, staged=True, commit="abc123")


def test_build_diff_context_reads_patch_file(tmp_path: Path) -> None:
    (tmp_path / "module.py").write_text("answer = 42\n")
    patch_path = tmp_path / "changes.patch"
    patch_path.write_text(
        "\n".join(
            [
                "diff --git a/module.py b/module.py",
                "--- a/module.py",
                "+++ b/module.py",
                "@@ -0,0 +1,1 @@",
                "+answer = 42",
            ]
        )
    )

    diff_context = build_diff_context(
        project_root=tmp_path,
        diff_path=str(patch_path),
        max_diff_lines=100,
    )

    assert diff_context.source == "patch"
    assert diff_context.commit_hash is None
    assert diff_context.commit_message is None
    assert diff_context.changed_files[0].path == "module.py"


def test_build_diff_context_reads_patch_against_explicit_project_root(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    (repo_root / "module.py").write_text("answer = 42\n")
    patch_path = tmp_path / "changes.patch"
    patch_path.write_text(
        "\n".join(
            [
                "diff --git a/module.py b/module.py",
                "--- a/module.py",
                "+++ b/module.py",
                "@@ -0,0 +1,1 @@",
                "+answer = 42",
            ]
        )
    )

    diff_context = build_diff_context(
        project_root=repo_root,
        diff_path=str(patch_path),
        max_diff_lines=100,
    )

    assert diff_context.project_root == repo_root.resolve()
    assert diff_context.changed_files[0].full_new_content == "answer = 42\n"


def test_build_diff_context_reads_repo_relative_fixture_patch_against_repo_root() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    patch_path = repo_root / "tests" / "fixtures" / "sample_diffs" / "clean.patch"

    diff_context = build_diff_context(
        project_root=repo_root,
        diff_path=str(patch_path),
        max_diff_lines=100,
    )

    assert [item.path for item in diff_context.changed_files] == [
        "tests/fixtures/sample_projects/clean_project/utils.py",
        "tests/fixtures/sample_projects/clean_project/test_utils.py",
    ]
    assert "normalize_username" in (diff_context.changed_files[0].full_new_content or "")
    assert "test_normalize_username" in (diff_context.changed_files[1].full_new_content or "")


def test_parse_diff_text_marks_deleted_files_explicitly(tmp_path: Path) -> None:
    raw_diff = "\n".join(
        [
            "diff --git a/legacy.py b/legacy.py",
            "deleted file mode 100644",
            "--- a/legacy.py",
            "+++ /dev/null",
            "@@ -1,2 +0,0 @@",
            '-print("legacy")',
            "-return 1",
        ]
    )

    diff_context = parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="patch",
        max_diff_lines=100,
    )

    changed_file = diff_context.changed_files[0]
    assert changed_file.path == "legacy.py"
    assert changed_file.old_path == "legacy.py"
    assert changed_file.new_path is None
    assert changed_file.change_type == "deleted"
    assert changed_file.is_deleted is True
    assert changed_file.exists_after is False
    assert changed_file.has_post_image is False
    assert changed_file.full_new_content is None


def test_parse_diff_text_staged_truncation_warning_has_self_review_hint(tmp_path: Path) -> None:
    raw_diff = "\n".join(
        [
            "diff --git a/sample.py b/sample.py",
            "--- a/sample.py",
            "+++ b/sample.py",
            "@@ -0,0 +1,3 @@",
            "+value = 1",
            "+print(value)",
            "+print('extra')",
        ]
    )

    diff_context = parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="staged",
        max_diff_lines=4,
    )

    assert diff_context.truncated is True
    assert "fuller staged self-review" in diff_context.warnings[0]
    assert "retained_lines=4" in diff_context.warnings[0]
