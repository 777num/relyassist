"""Pinned LangGraph MDX transformations. Preserve one line per upstream line."""

import re

_JS_FENCE = re.compile(r"^(?:js|javascript|ts|typescript|tsx|jsx|svelte|vue)\b", re.I)
_MDX_IMPORT = re.compile(r"""^import +(\w+) +from +['"](/snippets/[^'"]+\.mdx?)['"]""")
_FENCE = re.compile(r"^(\x60{3,}|~{3,})(.*)$")
_COMPONENT = re.compile(r"^</?(?:[A-Z]\w*|agent_chat_ui)(?:\s+[^<>]*)?/?\s*>$")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def imports(text: str) -> dict[str, str]:
    return {
        match[1]: "src" + match[2]
        for line in text.splitlines()
        if (match := _MDX_IMPORT.match(line))
    }


def python_lines(text: str, *, keep_references: bool = False) -> str:
    """Drop language branches, MDX chrome and JS examples, preserving line numbers."""
    output = []
    js = False
    fence = ""
    skip = False
    for line in text.splitlines():
        stripped = line.strip()
        marker = _FENCE.match(stripped)
        include = not js
        if fence:
            include = not skip
            if stripped.startswith(fence) and not stripped[len(fence) :].strip(fence[0]):
                fence = ""
                skip = False
        elif marker:
            fence = marker[1]
            skip = js or bool(_JS_FENCE.match(marker[2].lstrip()))
            include = not skip
        elif stripped in (":::js", ":::python", ":::"):
            js = stripped == ":::js"
            include = False
        elif (
            _MDX_IMPORT.match(line)
            or (line.startswith("import ") and "/snippets/" in line)
            or not keep_references and _COMPONENT.match(stripped)
        ):
            include = False
        output.append(line if include else "")
    return "\n".join(output)


def example_contexts(text: str) -> dict[str, str]:
    """Preserve the parent article's section for a code sample cited at its own URL."""
    lookup = imports(text)
    headings = {}
    result = {}
    fence = ""
    for line in python_lines(text, keep_references=True).splitlines():
        marker = _FENCE.match(line.strip())
        if marker:
            fence = "" if fence else marker[1]
        if fence:
            continue
        if match := _HEADING.match(line):
            level = len(match[1])
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = match[2]
        for component in re.findall(r"<(\w+)\b", line):
            if path := lookup.get(component):
                result.setdefault(path, " > ".join(headings.values()) or "Introduction")
    return result


# Explicit requirements from the pinned guides and tagged changelog. Some pages
# cover both long-standing APIs and new ones, so narrow individual sections.
_MINIMUM = {
    "checkpointers": {"Optimize checkpoint storage": "1.2"},
    "fault-tolerance": {
        heading: "1.2"
        for heading in (
            "Timeouts",
            "Error handling",
            "Graph defaults",
            "Graceful shutdown",
            "Recovery strategies",
            "Limitations",
        )
    },
    "graph-api-nodes": {
        "Set node timeouts": "1.2",
        "Handle node errors": "1.2",
        "Set graph-wide node defaults": "1.2",
        "Access server info inside a node": "1.1.5",
        "Access drain state inside a node": "1.2",
    },
    "interrupts": {"Define an interrupt response schema": "1.2.12"},
    "pregel": {"DeltaChannel": "1.2"},
}
_PAGE_MINIMUM = {"streaming": "1.1", "custom-stream-channels": "1.2", "event-streaming": "1.2"}


def changelog_lines(text: str) -> str:
    """Keep LangGraph-tagged updates from the shared releases page."""
    active = False
    output = []
    for line in text.splitlines():
        if line.startswith("<Update "):
            active = '"langgraph"' in line
        if line.startswith("</Update>"):
            active = False
        if active and line.startswith("    ## "):
            line = line[4:]
        output.append(line if active else "")
    return "\n".join(output)


def scope(source: dict, heading: str, body: str) -> str:
    default = source.get("version_scope", "")
    if source.get("format") != "langgraph-python-mdx-v1":
        return default
    path = (source.get("parent_paths") or [source["path"]])[0]
    page = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    minima = [_PAGE_MINIMUM.get(page, "1.0")]
    if page == "changelog" and (release := re.search(r"v(1\.\d+\.\d+)", heading)):
        minima.append(release[1])
    for part in heading.split(" > "):
        minima.append(_MINIMUM.get(page, {}).get(part, "1.0"))
    if re.search(r"""version\s*=\s*["']v2["']""", body):
        minima.append("1.1")
    if "DeltaChannel" in body:
        minima.append("1.2")
    minima.extend(re.findall(r"langgraph>=([1]\.\d+(?:\.\d+)?)", body))
    floor = max(minima, key=lambda v: tuple(map(int, v.split("."))))
    return f">={floor},<2" if floor != "1.0.0" else default
