"""Parse the line-oriented template text into section blocks.

The grammar is deliberately small, so that the only thing a reader needs in order to know what a template
means is the text itself:

    # comment                      `#` starts a comment anywhere on the line
    [section]                      opens a block; `[source:NAME]` defines a citation
    key = value                    one key per line; the first `=` splits key from value

Nothing here knows what a key *means* -- ``build.py`` owns that -- but every structural mistake (a value
line before any header, an unterminated header, a key repeated inside one block, a key that the format does
not define, a single section that appears twice) is refused here, with the line number.
"""
from __future__ import annotations

import re

from .errors import TemplateRefusal, item, refuse
from .mapping import FIELDS, PROVENANCE, REPEATABLE, SOURCES, TEMPLATE_ONLY

SECTION_RE = re.compile(r"^\[([A-Za-z0-9_.:\-]+)\]$")

#: Every section name the format defines.
KNOWN = set(FIELDS) | {SOURCES, PROVENANCE}

#: Sections that may appear at most once.
SINGLE = tuple(name for name in FIELDS if name not in REPEATABLE and name != SOURCES)


def strip_comment(line: str) -> str:
    return line.split("#", 1)[0]


def parse_text(text: str, origin: str = "<template>"):
    blocks = []
    current = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = strip_comment(raw).strip()
        if not line:
            continue
        if line.startswith("["):
            current = _open_section(line, lineno, origin)
            blocks.append(current)
            continue
        if current is None:
            refuse("malformed-line", "a value line may not appear before the first `[section]` header",
                   template=origin, line=lineno)
        _add_entry(current, line, lineno, origin)
    if not blocks:
        refuse("empty-template", "the template declares no section at all", template=origin, line=1)
    _check_singles(blocks, origin)
    return blocks


def _open_section(line: str, lineno: int, origin: str):
    match = SECTION_RE.match(line)
    if not match:
        refuse("unknown-section", "`%s` is not a section header of the form `[name]`" % line,
               template=origin, line=lineno)
    name = match.group(1)
    source_name = None
    if name.startswith(SOURCES + ":"):
        section, source_name = SOURCES, name[len(SOURCES) + 1:]
        if not source_name:
            refuse("unknown-section", "a `[source:...]` header must name the source it defines",
                   template=origin, line=lineno)
    else:
        section = name
    if section not in KNOWN:
        refuse("unknown-section", "`[%s]` is not a section this format defines" % name,
               template=origin, line=lineno)
    return {"section": section, "name": source_name, "line": lineno, "entries": {}}


def _add_entry(block, line: str, lineno: int, origin: str) -> None:
    if "=" not in line:
        refuse("malformed-line", "`%s` is not `key = value`" % line, template=origin, line=lineno)
    key, value = line.split("=", 1)
    key, value = key.strip(), value.strip()
    if not key:
        refuse("malformed-line", "this value line has an empty key", template=origin, line=lineno)
    section = block["section"]
    if section != PROVENANCE:
        # In `[provenance]` the key is a JSON Pointer, and which pointers exist is only known once the
        # document has been assembled; here every other section has a closed key set.
        allowed = FIELDS[section]
        if key not in allowed and key not in TEMPLATE_ONLY.get(section, {}):
            refuse("unknown-key", "`%s` is not a key of `[%s]`" % (key, section),
                   template=origin, line=lineno, template_key="%s.%s" % (section, key))
    if key in block["entries"]:
        first_line = block["entries"][key][1]
        refuse("duplicate-key",
               "`%s` appears twice in the same `[%s]` block (first at line %d)" % (key, section, first_line),
               template=origin, line=lineno, template_key="%s.%s" % (section, key))
    block["entries"][key] = (value, lineno)


def _check_singles(blocks, origin: str) -> None:
    seen = {}
    for block in blocks:
        section = block["section"]
        if section in SINGLE:
            if section in seen:
                refuse("duplicate-section",
                       "`[%s]` appears twice (first at line %d)" % (section, seen[section]),
                       template=origin, line=block["line"], template_key="[%s]" % section)
            seen[section] = block["line"]
    missing = []
    for section in SINGLE:
        if section in seen:
            continue
        first_key = next(iter(FIELDS[section]))
        pointer, _kind, _required = FIELDS[section][first_key]
        missing.append(item("missing-section",
                            "the template has no `[%s]` section" % section,
                            pointer=pointer, template_key="[%s]" % section, line=None))
    if missing:
        raise TemplateRefusal("missing-section", missing, template=origin)
