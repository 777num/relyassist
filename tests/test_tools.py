from pathlib import Path

import pytest

from relyassist.environment import MAX_MANIFEST_BYTES, read_project_dependencies


def manifest(project: Path, text: str) -> Path:
    project.mkdir(parents=True, exist_ok=True)
    (project / "pyproject.toml").write_text(text, encoding="utf-8")
    return project


def test_declarations_and_lock_resolution_are_distinct(tmp_path):
    project = manifest(tmp_path / "project", '[project]\ndependencies=["LangGraph>=0.6,<0.7"]\n')
    (project / "uv.lock").write_text(
        'version=1\n[[package]]\nname="langgraph"\nversion="0.6.6"\n', encoding="utf-8"
    )
    (project / ".env").write_text("SECRET=should-never-appear", encoding="utf-8")
    result = read_project_dependencies(str(project), [tmp_path])
    assert result.ok
    dependency = result.data["dependencies"][0]
    assert dependency["name"] == "langgraph"
    assert dependency["declared"] == "<0.7,>=0.6"
    assert dependency["resolved"] == "0.6.6"
    assert result.data["runtime_verified"] is False
    assert "should-never-appear" not in result.model_dump_json()
    assert result.data["conflicts"] == []


def test_stale_lock_is_visible_but_not_runtime_claim(tmp_path):
    project = manifest(tmp_path / "project", '[project]\ndependencies=["langgraph>=1,<2"]\n')
    (project / "uv.lock").write_text(
        '[[package]]\nname="langgraph"\nversion="0.6.6"\n', encoding="utf-8"
    )
    result = read_project_dependencies(str(project), [tmp_path])
    assert result.ok
    assert result.data["conflicts"] == ["langgraph"]
    assert result.data["dependencies"][0]["conflict"] is True
    assert "lock freshness" in " ".join(result.data["warnings"])


def test_multiple_lock_resolutions_require_environment_selection(tmp_path):
    project = manifest(tmp_path / "project", '[project]\ndependencies=["httpx"]\n')
    (project / "uv.lock").write_text(
        '[[package]]\nname="httpx"\nversion="0.27.2"\n'
        '[[package]]\nname="httpx"\nversion="0.28.1"\n',
        encoding="utf-8",
    )
    result = read_project_dependencies(str(project), [tmp_path])
    assert result.ok
    entry = result.data["dependencies"][0]
    assert entry["resolved"] is None
    assert entry["resolved_versions"] == ["0.27.2", "0.28.1"]
    assert result.data["warnings"]


def test_requirements_does_not_follow_includes_or_expose_url_credentials(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "requirements.txt").write_text(
        "-r ../private.txt\n"
        "--index-url https://username:password@example.test/simple\n"
        "httpx>=0.28 # commentary\n"
        "private-package @ https://username:password@example.test/private.whl\n",
        encoding="utf-8",
    )
    result = read_project_dependencies(str(project), [tmp_path])
    assert result.ok
    assert {entry["name"] for entry in result.data["dependencies"]} == {"httpx", "private-package"}
    assert "password" not in result.model_dump_json()
    assert "external files are not followed" in " ".join(result.data["warnings"])


def test_outside_root_and_disabled_tool_do_not_read_files(tmp_path):
    project = manifest(tmp_path / "outside", '[project]\ndependencies=["private-package"]\n')
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    for roots in ([], [allowed]):
        result = read_project_dependencies(str(project), roots)
        assert not result.ok
        assert result.error_code == "PROJECT_ACCESS_DENIED"
        assert "private-package" not in result.model_dump_json()


def test_symlinked_manifest_cannot_escape_selected_project(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "outside.toml"
    outside.write_text('[project]\ndependencies=["secret-package"]', encoding="utf-8")
    try:
        (project / "pyproject.toml").symlink_to(outside)
    except OSError:
        pytest.skip("Creating symlinks is unavailable for this Windows account")
    result = read_project_dependencies(str(project), [tmp_path])
    assert result.error_code == "PROJECT_ACCESS_DENIED"


def test_invalid_toml_and_size_limit_return_typed_business_failure(tmp_path):
    project = manifest(tmp_path / "project", "[project\nSECRET=do-not-echo")
    result = read_project_dependencies(str(project), [tmp_path])
    assert result.error_code == "MANIFEST_PARSE_ERROR"
    assert "do-not-echo" not in result.model_dump_json()
    (project / "pyproject.toml").write_bytes(b"#" * (MAX_MANIFEST_BYTES + 1))
    assert read_project_dependencies(str(project), [tmp_path]).error_code == "MANIFEST_TOO_LARGE"


def test_no_manifest_and_no_directory(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert (
        read_project_dependencies(str(empty), [tmp_path]).error_code
        == "DEPENDENCY_MANIFEST_NOT_FOUND"
    )
    assert (
        read_project_dependencies(str(tmp_path / "absent"), [tmp_path]).error_code
        == "PROJECT_NOT_FOUND"
    )
    file = tmp_path / "file.txt"
    file.write_text("ignored", encoding="utf-8")
    assert read_project_dependencies(str(file), [tmp_path]).error_code == "INVALID_PROJECT_PATH"


def test_bad_dependency_is_not_silently_accepted(tmp_path):
    project = manifest(tmp_path / "project", '[project]\ndependencies=["!!!"]\n')
    assert read_project_dependencies(str(project), [tmp_path]).error_code == "MANIFEST_PARSE_ERROR"
