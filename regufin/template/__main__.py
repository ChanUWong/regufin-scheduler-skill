"""``python3 -m regufin.template <template> --out <spec.json> [--questions <report.json>]``

Exit codes
    0   the template compiled and ``regufin.spec.validate`` accepted the document; the file was written
    2   the template was refused (or the compiled document was rejected by the validator); nothing written
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from regufin.spec import validate as spec_validate

from .build import compile_file
from .errors import TemplateRefusal


def _render(refusal: TemplateRefusal, template: str) -> str:
    first = refusal.items[0] if refusal.items else {}
    lines = ["REFUSED - the template was refused; no specification was written",
             "  rc           : 2",
             "  template     : %s" % template,
             "  reason       : %s" % refusal.kind]
    line = first.get("line")
    if line is not None:
        lines.append("  at           : %s:%s" % (template, line))
    for label, key in (("template key", "template_key"), ("pointer", "pointer"),
                       ("problem", "problem")):
        value = first.get(key)
        if value is not None:
            lines.append("  %-12s : %s" % (label, value))
    if len(refusal.items) > 1:
        lines.append("  further items: %d more, all listed in the --questions report"
                     % (len(refusal.items) - 1))
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m regufin.template",
        description="Compile a line-oriented scheduling template into a scheduling specification.")
    parser.add_argument("template", help="the template file to compile")
    parser.add_argument("--out", required=True, help="where to write the compiled specification")
    parser.add_argument("--questions", default=None,
                        help="where to write a machine-readable report if the template is refused")
    args = parser.parse_args(argv)

    try:
        document = compile_file(args.template)
    except TemplateRefusal as refusal:
        print(_render(refusal, args.template))
        if args.questions:
            payload = refusal.to_dict()
            payload["template"] = args.template
            Path(args.questions).write_text(
                json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        return 2

    result = spec_validate(document)
    if not result.accepted:
        violations = [str(violation) for violation in result.violations]
        print("REFUSED - `regufin.spec.validate` rejected the compiled document; "
              "no specification was written")
        print("  rc           : 2")
        print("  template     : %s" % args.template)
        print("  violations   : %d" % len(violations))
        for violation in violations:
            print("    - %s" % violation)
        if args.questions:
            payload = {"refused": True, "reason": "validator-rejected", "template": args.template,
                       "items": [], "validator_violations": violations,
                       "generated_spec_written": False}
            Path(args.questions).write_text(
                json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        return 2

    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    Path(args.out).write_text(text, encoding="utf-8")
    print("ACCEPTED - the template compiled and regufin.spec.validate accepted the document")
    print("  template     : %s" % args.template)
    print("  wrote        : %s" % args.out)
    print("  status       : %s (confirmation is a separate, later step)" % document["status"])
    print("  employees    : %d" % len(document["employees"]))
    print("  tasks        : %d" % len(document["tasks"]))
    print("  provenance   : %d pointers" % len(document["_sources"]))
    digest = getattr(result, "digest", None)
    if digest:
        print("  digest       : %s" % digest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
