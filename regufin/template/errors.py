"""Refusals raised while compiling a template.

A refusal is a *result*: it names what is wrong, where in the template, and which JSON Pointer the value
would have occupied. Nothing is written when one is raised, so a half-built document cannot be mistaken
for an accepted one.
"""
from __future__ import annotations


def item(kind, problem, *, pointer=None, template_key=None, line=None, **extra):
    """One refusal item: enough for a human to fix the template without guessing."""
    payload = {"kind": kind, "problem": problem, "pointer": pointer,
               "template_key": template_key, "line": line}
    payload.update(extra)
    return payload


class TemplateRefusal(Exception):
    """A template that cannot be compiled into a specification."""

    def __init__(self, kind, items, template=None, line=None):
        self.kind = kind
        self.items = list(items)
        self.template = template
        if line is not None:
            self.line = line
        else:
            self.line = self.items[0]["line"] if self.items else None
        first = self.items[0]["problem"] if self.items else kind
        super().__init__("%s: %s" % (kind, first))

    def to_dict(self):
        return {"refused": True, "reason": self.kind, "template": self.template,
                "items": self.items, "generated_spec_written": False}


def refuse(kind, problem, *, template=None, line=None, **extra):
    raise TemplateRefusal(kind, [item(kind, problem, line=line, **extra)],
                          template=template, line=line)
