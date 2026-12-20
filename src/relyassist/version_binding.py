"""Separate user intent from manifest evidence, which expires after one turn."""

import re

from packaging.utils import canonicalize_name
from packaging.version import VERSION_PATTERN

from relyassist.models import ChatRequest, ToolResult


def requires_patch_evidence(question: str, version: str | None, hits: list) -> bool:
    """A general guide does not establish a workaround for a reported release-specific bug."""
    if not version or not hits or any(h.chunk.version_scope.startswith("==") for h in hits):
        return False
    asks_for_workaround = re.search(
        r"\bwork[ -]?arounds?\b|临时修复|规避方案|绕过(?:方案|办法|这个|该)|变通办法",
        question,
        re.I,
    )
    specific = re.search(r"\bversions?\b|\breleases?\b|\d+\.\d+\.\d+|版本|补丁", question, re.I)
    return bool(asks_for_workaround and specific)


_PACKAGE = r"(?<![a-z0-9_-])(langgraph|langchain)(?![a-z0-9_-])"
# Avoid interpreting 0.6.* or an abbreviated prefix of 0.6.6rc1 as a stable release.
_VERSION = rf"(?=v?\d+\.\d)({VERSION_PATTERN})(?![a-z0-9+_*]|\.[\da-z*])"
_NAMED = re.compile(_PACKAGE + r"\s*(?:==|@|版本(?:为|是)?|version)?\s*" + _VERSION, re.I | re.X)
_CORRECTION = re.compile(r"(?:改成|改为|换成|版本是|版本为|用版本)\s*" + _VERSION, re.I | re.X)
_RANGE = re.compile(
    rf"(?:{_PACKAGE}\s*(?:版本(?:为|是)?|version)?|改成|改为|换成|版本是|版本为|用版本)"
    r"\s*(?:(?:>=?|<=?|!=|~=|\^|~)\s*v?\d|(?:==|@)?\s*v?\d+(?:\.\d+)*\.[*x])",
    re.I,
)
_REPLY = re.compile(
    r"(?:版本(?:是|为)?\s*[:：]?\s*)?([<>=!~^]*\s*v?\d+\.[a-z0-9*._+!-]+"
    r"(?:\s*,\s*[<>=!~^]*\s*v?\d+[a-z0-9*._+!-]*)*)[。！]?",
    re.I,
)


def initial_environment(request: ChatRequest, previous: dict, saved: dict) -> dict:
    """Only a user-selected target can persist across turns in the same scope."""
    named = re.search(_PACKAGE, request.message, re.I)
    package = canonicalize_name(
        request.package
        or (named and named.group(1))
        or previous.get("package")
        or saved.get("package")
        or "langgraph"
    )
    # Omitted/null inherits. The UI sends an empty string to actively detach a project.
    path = (
        previous.get("project_path")
        if request.project_path is None
        else (request.project_path.strip() or None)
    )
    same_scope = previous.get("package") == package and previous.get("project_path") == path
    reply = _REPLY.fullmatch(request.message.strip()) if same_scope else None
    version = request.version
    if not version and reply:
        version = reply.group(1).strip()
    elif not version:
        named_versions = list(_NAMED.finditer(request.message))
        targets = [m.group(2) for m in named_versions if m.group(1).lower() == package]
        if targets:
            version = targets[-1]
        elif not named_versions:
            corrections = list(_CORRECTION.finditer(request.message))
            if corrections:
                version = corrections[-1].group(1)

    source = "current_request" if version else "unknown"
    if not request.version and any(
        not m[1] or m[1].lower() == package for m in _RANGE.finditer(request.message)
    ):
        # An explicit range in a sentence must not fall back to the previous exact target.
        source, version = "invalid_target", None
    elif reply:
        # Reject range/wildcard replies before retrieval. Do not reuse a previous
        # version just because the user's correction is not an exact version.
        if re.fullmatch(_VERSION, version, re.I | re.X):
            source = "version_reply"
        else:
            source, version = "invalid_target", None
    elif (
        not version
        and same_scope
        and previous.get("version_source")
        in {"current_request", "conversation_target", "version_reply"}
    ):
        version = previous.get("version")
        source = "conversation_target"
    # A saved preference cannot repair missing or contradictory project evidence.
    if (
        not version
        and not reply
        and source != "invalid_target"
        and not path
        and canonicalize_name(saved.get("package") or "langgraph") == package
    ):
        version = saved.get("version")
        if version:
            source = "saved_preference"
    return {
        "package": package,
        "project_path": path,
        "version": version,
        "version_source": source,
        "runtime_verified": False,
    }


def bind_project_version(env: dict, result: ToolResult) -> list[str]:
    """Apply this turn's manifest observation to a fresh environment and return warnings."""
    warnings = []
    package = env["package"]
    candidate = None
    if not result.ok:
        env["mcp_error_code"] = result.error_code
        reason = "tool_error"
        warnings.append(f"项目依赖读取失败（{result.error_code}），无法核实当前锁定版本。")
    else:
        data = result.data or {}
        warnings.extend(data.get("warnings", []))
        deps = env["dependencies"] = data.get("dependencies", [])
        dep = next((d for d in deps if canonicalize_name(d["name"]) == package), None)
        if dep and dep.get("resolved"):
            env["locked_version"] = dep["resolved"]
        if not dep:
            reason = "target_missing"
            warnings.append(f"依赖清单中未找到 {package}。")
        elif dep.get("conflict"):
            reason = "lock_conflict"
            warnings.append(f"{package} 的锁定版本与依赖声明冲突，请检查锁文件是否过期。")
        elif len(dep.get("resolved_versions", [])) > 1:
            reason = "multiple_resolutions"
            warnings.append(f"锁文件中 {package} 有多个版本，请核对目标平台的解析结果。")
        elif dep.get("resolved"):
            candidate, reason = dep["resolved"], "lockfile"
        elif dep.get("declared_pin") and "uv.lock" not in dep.get("sources", []):
            candidate, reason = dep["declared_pin"], "declaration_pin"
            warnings.append(f"{package} 只有精确声明 {candidate}，未验证实际安装版本。")
        else:
            reason = "unpinned_declaration"
            warnings.append(f"现有声明无法唯一确定 {package} 的版本。")

    if candidate:
        if not env.get("version"):
            env.update(version=candidate, version_source=reason)
        elif env["version"] != candidate:
            warnings.append(
                f"检索目标 {env['version']} 与项目记录 {candidate} 不同，按指定目标检索。"
            )
    elif env.get("version"):
        warnings.append(f"仅按指定目标 {env['version']} 检索，不推断项目实际版本。")
    env["version_reason"] = reason
    return warnings
