"""Read explicitly selected project manifests without executing project code.

Declarations, lock-file resolutions and the actual running environment are different
things. This tool reports the first two and never claims to inspect the third.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from relyassist.models import ToolResult

MAX_MANIFEST_BYTES = 512 * 1024
MAX_LOCK_BYTES = 4 * 1024 * 1024
MAX_REQUIREMENTS_FILES = 20
MAX_DEPENDENCIES = 2000


class ManifestError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _read_manifest(path: Path, project: Path, limit: int) -> str:
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(project) or not resolved.is_file():
        raise ManifestError(
            "PROJECT_ACCESS_DENIED", f"Manifest escapes selected project: {path.name}"
        )
    if resolved.stat().st_size > limit:
        raise ManifestError("MANIFEST_TOO_LARGE", f"Manifest exceeds size limit: {path.name}")
    # The bounded read also enforces the limit if a file grows after stat().
    with resolved.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ManifestError("MANIFEST_TOO_LARGE", f"Manifest exceeds size limit: {path.name}")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ManifestError("MANIFEST_PARSE_ERROR", f"Manifest is not UTF-8: {path.name}") from exc


def _toml(text: str, name: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        # Do not echo manifest lines: dependency URLs can contain credentials.
        raise ManifestError("MANIFEST_PARSE_ERROR", f"Invalid TOML in {name}") from exc


def _requirement(raw: str, source: str) -> Requirement:
    try:
        return Requirement(raw)
    except InvalidRequirement as exc:
        raise ManifestError(
            "MANIFEST_PARSE_ERROR", f"Invalid dependency declaration in {source}"
        ) from exc


def _declared_pin(declarations: list[tuple[Requirement, str]]) -> str | None:
    """An unconditional main dependency can constrain search, never prove installation."""
    pins = {
        Version(spec.version)
        for req, source in declarations
        if source in {"pyproject.toml:project.dependencies", "requirements.txt"} and not req.marker
        for spec in req.specifier
        if spec.operator == "==" and "*" not in spec.version
    }
    if len(pins) != 1:
        return None
    pin = pins.pop()
    # If any variant rules out the pin, the target would depend on a profile
    # or platform we have not established. Never evaluate markers on the server.
    if any(req.url or not req.specifier.contains(pin, prereleases=True) for req, _ in declarations):
        return None
    return str(pin)


def _requirements_lines(text: str):
    """Join continuations without following -r/-c or processing index options."""
    pending = ""
    for line in text.splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#"):
            continue
        if clean.endswith("\\"):
            pending += clean[:-1].strip() + " "
            continue
        logical = pending + clean
        pending = ""
        yield re.split(r"\s+#", logical, maxsplit=1)[0].strip()
    if pending:
        raise ManifestError("MANIFEST_PARSE_ERROR", "Unfinished requirements continuation")


def read_project_dependencies(project_path: str, allowed_roots: list[Path]) -> ToolResult:
    """Read pyproject.toml, uv.lock and requirements*.txt inside an allowed project.

    No imports, shell commands, installed-package probing, recursive includes or
    arbitrary file reads are performed. Symlink targets must stay inside the
    selected project, even when another location also belongs to an allowed root.
    """
    if not allowed_roots:
        return ToolResult(
            ok=False,
            error_code="PROJECT_ACCESS_DENIED",
            error="No project roots have been explicitly allowed.",
        )
    try:
        project = Path(project_path).resolve(strict=True)
        roots = [Path(root).resolve() for root in allowed_roots]
        if not any(project.is_relative_to(root) for root in roots):
            raise ManifestError("PROJECT_ACCESS_DENIED", "Project is outside the allowed roots.")
        if not project.is_dir():
            raise ManifestError("INVALID_PROJECT_PATH", "Select a project directory, not a file.")

        rows: dict[str, dict[str, Any]] = {}
        requirements: dict[str, list[tuple[Requirement, str]]] = {}
        warnings: list[str] = []
        manifests: list[str] = []

        def row(name: str) -> dict[str, Any]:
            normalized = canonicalize_name(name)
            if normalized not in rows:
                if len(rows) >= MAX_DEPENDENCIES:
                    raise ManifestError("MANIFEST_TOO_LARGE", "Too many dependency entries.")
                rows[normalized] = {
                    "name": normalized,
                    "declared": None,
                    "resolved": None,
                    "source": "",
                    "declarations": [],
                    "resolved_versions": [],
                    "sources": [],
                    "conflict": False,
                }
            return rows[normalized]

        def declaration(raw: str, source: str) -> None:
            req = _requirement(raw, source)
            entry = row(req.name)
            # Keep useful constraints/markers, but never echo URL credentials.
            display = str(req.specifier) or ("[direct URL]" if req.url else "*")
            if req.marker:
                display += f"; {req.marker}"
            if display not in entry["declarations"]:
                entry["declarations"].append(display)
            if source not in entry["sources"]:
                entry["sources"].append(source)
            requirements.setdefault(canonicalize_name(req.name), []).append((req, source))

        pyproject = project / "pyproject.toml"
        if pyproject.exists() or pyproject.is_symlink():
            parsed = _toml(_read_manifest(pyproject, project, MAX_MANIFEST_BYTES), pyproject.name)
            manifests.append(pyproject.name)
            metadata = parsed.get("project", {})
            if not isinstance(metadata, dict):
                raise ManifestError("MANIFEST_PARSE_ERROR", "project must be a TOML table.")
            dependencies = metadata.get("dependencies", [])
            if not isinstance(dependencies, list) or not all(
                isinstance(x, str) for x in dependencies
            ):
                raise ManifestError("MANIFEST_PARSE_ERROR", "project.dependencies must be strings.")
            for dependency in dependencies:
                declaration(dependency, "pyproject.toml:project.dependencies")
            optional = metadata.get("optional-dependencies", {})
            if not isinstance(optional, dict):
                raise ManifestError(
                    "MANIFEST_PARSE_ERROR", "optional-dependencies must be a table."
                )
            for group, entries in optional.items():
                if not isinstance(entries, list) or not all(isinstance(x, str) for x in entries):
                    raise ManifestError(
                        "MANIFEST_PARSE_ERROR", "Optional dependency groups must be strings."
                    )
                for dependency in entries:
                    declaration(dependency, f"pyproject.toml:optional.{group}")
            if "poetry" in parsed.get("tool", {}) and not dependencies:
                warnings.append(
                    "Poetry-specific dependency tables are not parsed; use PEP 621 or a lock file."
                )

        req_files = sorted(project.glob("requirements*.txt"))
        if len(req_files) > MAX_REQUIREMENTS_FILES:
            raise ManifestError("MANIFEST_TOO_LARGE", "Too many requirements files.")
        for path in req_files:
            text = _read_manifest(path, project, MAX_MANIFEST_BYTES)
            manifests.append(path.name)
            for logical in _requirements_lines(text):
                if logical.startswith("-"):
                    warnings.append(
                        f"Ignored pip option/include in {path.name}; external files are not followed."
                    )
                    continue
                # pip's --hash options are installer metadata, not a PEP 508 requirement.
                logical = re.split(r"\s+--hash=", logical, maxsplit=1)[0].strip()
                declaration(logical, path.name)

        lock = project / "uv.lock"
        if lock.exists() or lock.is_symlink():
            parsed = _toml(_read_manifest(lock, project, MAX_LOCK_BYTES), lock.name)
            manifests.append(lock.name)
            packages = parsed.get("package", [])
            if not isinstance(packages, list):
                raise ManifestError(
                    "MANIFEST_PARSE_ERROR", "uv.lock package entries must be an array."
                )
            for package in packages:
                if not isinstance(package, dict) or not isinstance(package.get("name"), str):
                    raise ManifestError("MANIFEST_PARSE_ERROR", "Invalid package entry in uv.lock.")
                name = package["name"]
                version = package.get("version")
                source = package.get("source", {})
                if isinstance(source, dict) and ("editable" in source or "virtual" in source):
                    continue
                entry = row(name)
                if version is not None:
                    try:
                        Version(str(version))
                    except InvalidVersion as exc:
                        raise ManifestError(
                            "MANIFEST_PARSE_ERROR", "Invalid package version in uv.lock."
                        ) from exc
                    if str(version) not in entry["resolved_versions"]:
                        entry["resolved_versions"].append(str(version))
                if "uv.lock" not in entry["sources"]:
                    entry["sources"].append("uv.lock")

        if not manifests:
            raise ManifestError(
                "DEPENDENCY_MANIFEST_NOT_FOUND",
                "No pyproject.toml, uv.lock or requirements*.txt found in the selected directory.",
            )
        conflicts: list[str] = []
        for name, entry in rows.items():
            entry["declared"] = " | ".join(entry["declarations"]) or None
            entry["source"] = ", ".join(entry["sources"])
            versions = sorted(entry["resolved_versions"], key=Version)
            entry["resolved_versions"] = versions
            entry["resolved"] = versions[0] if len(versions) == 1 else None
            if len(versions) > 1:
                warnings.append(
                    f"{name}: lock contains several resolutions; target platform is needed."
                )
            declarations = requirements.get(name, [])
            entry["declared_pin"] = _declared_pin(declarations)
            for req, source in declarations:
                # Marked/optional declarations may intentionally vary by environment.
                if (
                    req.marker
                    or source.startswith("pyproject.toml:optional.")
                    or not req.specifier
                    or not versions
                ):
                    continue
                if not any(req.specifier.contains(v, prereleases=True) for v in versions):
                    entry["conflict"] = True
                    if name not in conflicts:
                        conflicts.append(name)
                        warnings.append(
                            f"{name}: lock resolution does not satisfy a declaration; verify lock freshness."
                        )
        if not rows:
            warnings.append("The selected manifests contain no supported dependency entries.")
        return ToolResult(
            ok=True,
            data={
                "project_path": str(project),
                "dependencies": sorted(rows.values(), key=lambda entry: entry["name"]),
                "manifests": manifests,
                "warnings": list(dict.fromkeys(warnings)),
                "conflicts": conflicts,
                "runtime_verified": False,
                "resolution_source": "uv.lock" if "uv.lock" in manifests else None,
            },
        )
    except ManifestError as exc:
        return ToolResult(ok=False, error_code=exc.code, error=str(exc))
    except FileNotFoundError:
        return ToolResult(
            ok=False, error_code="PROJECT_NOT_FOUND", error="Project or manifest no longer exists."
        )
    except (OSError, ValueError, TypeError):
        return ToolResult(
            ok=False,
            error_code="MANIFEST_READ_ERROR",
            error="Project manifests could not be read safely.",
        )
