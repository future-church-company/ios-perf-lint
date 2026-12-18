# SPDX-License-Identifier: CC0-1.0 OR 0BSD
"""Project-specific names the detectors read, and the allow-comment check. `configure` sets them from the config."""
from __future__ import annotations

import re
import sys
from collections.abc import Iterable

# Defaults: Apple's types only. A project adds its own through [names] in .ios-perf-lint.toml.
STORE_TYPES = r"(?!)"  # matches nothing until configured
RX_STORE_TYPED_BINDING = re.compile(r"(?!)")
RX_STORE_STATIC_CALL = re.compile(r"(?!)")
RX_STORE_BY_NAME = re.compile(r"(?!)")
RX_SQLITE_CALL = re.compile(r"\bsqlite3_\w+\s*\(")
TEXT_VIEW_TYPES = r"(?:UILabel|UITextView|UITextField)"
RX_IDLE_GATE = re.compile(r"\b(?:isScrolling|scrollPhase|\w*idle\w*|mayApply|whenApplicable|\w*[sS]till)\b", re.I)
RX_RENDER_CLOSURE_OWNER = re.compile(
    r"\b(?:ForEach|GeometryReader|ScrollViewReader|Canvas|TimelineView|ViewThatFits|AnyLayout)\b[^{}]*$"
)
RX_CALLBACK_MODIFIER_TEMPLATE = (
    r"(?:"
    r"\.\s*(?:onAppear|onDisappear|onChange|task|onReceive|onSubmit|onTapGesture|onChanged|onEnded"
    r"|onGeometryChange|onScrollGeometryChange|onPreferenceChange|dropDestination|accessibilityAction"
    r"|gesture|simultaneousGesture|highPriorityGesture{extra_modifiers})\b"
    r"|\b(?:Task|DispatchQueue\.\w+\.\w+|Button{buttons})\b"
    r"|\b(?:action|onDismiss{labels})\s*(?::|=)"
    r"|\b\w+(?:Changed|Ended|Handler|Callback|Action|Source)\s*="
    r")"
)

# Allow comments: `// ios-perf-lint:allow <rule> <reason>` on the line or the line above. A reason is required.
ALLOW_MARKERS: list[str] = [r"ios-perf-lint:allow\s+{rule}"]


def _alt(names: Iterable[str]) -> str:
    return "|".join(re.escape(n) for n in names)


def is_allowed(lines: list[str], line_no: int, rule_id: str) -> bool:
    """True when an allow comment with a reason for `rule_id` sits on `line_no` or the line above it."""
    rule = re.escape(rule_id)
    rx = re.compile(r"//\s*(?:" + "|".join(m.format(rule=rule) for m in ALLOW_MARKERS) + r")\s+\S")
    for idx in (line_no - 1, line_no - 2):
        if 0 <= idx < len(lines) and rx.search(lines[idx]):
            return True
    return False


def configure(names: dict, legacy_allow_marker: str | None = None) -> None:
    """Rebuild the configurable patterns and push them into the engine module."""
    g = globals()
    store_types = list(names.get("store_types", []))
    if store_types:
        alt = f"(?:{_alt(store_types)})"
        g["STORE_TYPES"] = alt
        g["RX_STORE_TYPED_BINDING"] = re.compile(
            rf"\b(?:let|var)\s+(\w+)\s*(?::\s*{alt}\b[?!]?|=\s*(?:try[?!]?\s+)?{alt}\s*\()"
        )
        g["RX_STORE_STATIC_CALL"] = re.compile(rf"\b{alt}\s*(?:\.\s*\w+\s*)?\.\s*\w+\s*\(")
    store_methods = list(names.get("store_methods", []))
    if store_methods:
        g["RX_STORE_BY_NAME"] = re.compile(rf"\.\s*(?:{_alt(store_methods)})\s*\(")
    text_views = ["UILabel", "UITextView", "UITextField", *names.get("text_view_types", [])]
    g["TEXT_VIEW_TYPES"] = f"(?:{_alt(text_views)})"
    idle = list(names.get("idle_gates", []))
    g["RX_IDLE_GATE"] = re.compile(
        r"\b(?:isScrolling|scrollPhase|\w*idle\w*|mayApply|whenApplicable"
        + (f"|{_alt(idle)}" if idle else "") + r"|\w*[sS]till)\b", re.I
    )
    owners = ["ForEach", "GeometryReader", "ScrollViewReader", "Canvas", "TimelineView", "ViewThatFits", "AnyLayout",
              *names.get("lazy_containers", [])]
    g["RX_RENDER_CLOSURE_OWNER"] = re.compile(rf"\b(?:{_alt(owners)})\b[^{{}}]*$")
    buttons = names.get("button_types", [])
    labels = names.get("callback_labels", [])
    modifiers = names.get("callback_modifiers", [])
    callback = re.compile(RX_CALLBACK_MODIFIER_TEMPLATE.format(
        buttons="".join("|" + re.escape(b) for b in buttons),
        labels="".join("|" + re.escape(x) for x in labels),
        extra_modifiers="".join("|" + re.escape(x) for x in modifiers),
    ))
    ALLOW_MARKERS[:] = [r"ios-perf-lint:allow\s+{rule}"]
    if legacy_allow_marker:
        ALLOW_MARKERS.append(re.escape(legacy_allow_marker) + "{rule}")
    engine = sys.modules.get(__package__ + "._engine")
    if engine is not None:
        for name in ("STORE_TYPES", "RX_STORE_TYPED_BINDING", "RX_STORE_STATIC_CALL", "RX_STORE_BY_NAME",
                     "TEXT_VIEW_TYPES", "RX_IDLE_GATE", "RX_RENDER_CLOSURE_OWNER"):
            setattr(engine, name, g[name])
        engine.RX_CALLBACK_MODIFIER = callback


RX_CALLBACK_MODIFIER = re.compile(RX_CALLBACK_MODIFIER_TEMPLATE.format(buttons="", labels="", extra_modifiers=""))
