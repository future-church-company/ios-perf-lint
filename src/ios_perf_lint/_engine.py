# SPDX-License-Identifier: CC0-1.0 OR 0BSD
# Extracted from the perf linter of the andcross iOS app, where these rules started.
"""The scanning engine: a fast Swift lexer, scope finders, main-actor inference and the rules' detectors."""
from __future__ import annotations

import bisect
import re
from collections import Counter, defaultdict  # noqa: F401
from dataclasses import dataclass
from pathlib import Path  # noqa: F401

from ._rules import RULES, RULE_BY_ID, RULE_ORDER, RuleSpec  # noqa: F401
from ._house import (  # noqa: F401  (configurable names; see config.py)
    STORE_TYPES, RX_STORE_TYPED_BINDING, RX_STORE_STATIC_CALL, RX_STORE_BY_NAME, RX_SQLITE_CALL, TEXT_VIEW_TYPES,
    RX_IDLE_GATE, RX_RENDER_CLOSURE_OWNER, RX_CALLBACK_MODIFIER, is_allowed,
)

@dataclass(frozen=True)
class Hit:
    rule: str
    path: str
    line: int
    snippet: str


# Jump directly to comment / string boundaries in C instead of scanning char-by-char.
RX_LEX_TOKEN = re.compile(r'//[^\n]*|/\*|#+"|"')


RX_BRACE_TOKEN = re.compile(r"[{}]")


RX_NEWLINE_REPLACE = re.compile(r"[^\n]")


def _blank_preserving_newlines(text: str) -> str:
    return RX_NEWLINE_REPLACE.sub(" ", text)


_STRIP_CACHE: dict[str, str] = {}


def strip_swift(src: str) -> str:
    """`_strip_swift` memoized for one run (the pre-passes and the scan strip the same files)."""
    out = _STRIP_CACHE.get(src)
    if out is None:
        out = _STRIP_CACHE[src] = _strip_swift(src)
    return out


def _strip_swift(src: str) -> str:
    """Return `src` with comments and string literal text replaced by spaces.

    Preserves exact string length and all newline positions so regex offsets map
    1-to-1 back to original line numbers. Handles Swift nested `/* ... */`
    comments, raw strings (`#"..."#`), multiline strings (`\"\"\"...\"\"\"`), and
    keeps `\\(...)` string interpolation expressions visible to the scanner.
    """
    n = len(src)
    out: list[str] = []
    pos = 0

    def skip_block_comment(start: int) -> int:
        depth = 1
        idx = start + 2
        while idx < n and depth > 0:
            nxt_open = src.find("/*", idx)
            nxt_close = src.find("*/", idx)
            if nxt_close == -1:
                idx = n
                break
            if nxt_open != -1 and nxt_open < nxt_close:
                depth += 1
                idx = nxt_open + 2
            else:
                depth -= 1
                idx = nxt_close + 2
        out.append(_blank_preserving_newlines(src[start:idx]))
        return idx

    def skip_string(start: int) -> int:
        j = start
        while j < n and src[j] == "#":
            j += 1
        hashes = j - start
        triple = src.startswith('"""', j)
        end_tok = ('"""' if triple else '"') + ("#" * hashes)
        interp_tok = "\\" + ("#" * hashes) + "("
        prefix_len = hashes + (3 if triple else 1)
        out.append(" " * prefix_len)
        idx = start + prefix_len
        while idx < n:
            if src.startswith(end_tok, idx):
                out.append(" " * len(end_tok))
                return idx + len(end_tok)
            if src.startswith(interp_tok, idx):
                out.append(" " * (len(interp_tok) - 1))
                out.append("(")
                idx += len(interp_tok)
                paren_depth = 1
                while idx < n and paren_depth > 0:
                    ch = src[idx]
                    if ch == "/" and idx + 1 < n and src[idx + 1] == "/":
                        nl = src.find("\n", idx)
                        end_c = n if nl == -1 else nl
                        out.append(" " * (end_c - idx))
                        idx = end_c
                        continue
                    if ch == "/" and idx + 1 < n and src[idx + 1] == "*":
                        idx = skip_block_comment(idx)
                        continue
                    if ch == '"' or (ch == "#" and _is_raw_string_start(src, idx)):
                        idx = skip_string(idx)
                        continue
                    if ch == "(":
                        paren_depth += 1
                    elif ch == ")":
                        paren_depth -= 1
                    out.append(ch)
                    idx += 1
                continue
            if hashes == 0 and src[idx] == "\\" and idx + 1 < n:
                out.append(" ")
                out.append("\n" if src[idx + 1] == "\n" else " ")
                idx += 2
                continue
            out.append("\n" if src[idx] == "\n" else " ")
            idx += 1
        return idx

    while pos < n:
        m = RX_LEX_TOKEN.search(src, pos)
        if m is None:
            out.append(src[pos:])
            break
        start = m.start()
        if start > pos:
            out.append(src[pos:start])
        tok = m.group(0)
        if tok.startswith("//"):
            out.append(" " * len(tok))
            pos = m.end()
        elif tok == "/*":
            pos = skip_block_comment(start)
        else:
            pos = skip_string(start)
    return "".join(out)


def _is_raw_string_start(src: str, i: int) -> bool:
    n = len(src)
    j = i
    while j < n and src[j] == "#":
        j += 1
    return j < n and src[j] == '"'


def build_line_index(src: str) -> list[int]:
    """Return 0-based character offset of each line start (index 0 => line 1)."""
    starts = [0]
    pos = src.find("\n")
    while pos != -1:
        starts.append(pos + 1)
        pos = src.find("\n", pos + 1)
    return starts


def offset_to_line(line_starts: list[int], offset: int) -> int:
    """Binary search 1-based line number for `offset`."""
    lo, hi = 0, len(line_starts) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if line_starts[mid] <= offset:
            lo = mid + 1
        else:
            hi = mid - 1
    return hi + 1


def match_braces(clean: str) -> dict[int, int]:
    """Map every `{` offset to its matching `}` offset using C-level regex jumps."""
    stack: list[int] = []
    pairs: dict[int, int] = {}
    for m in RX_BRACE_TOKEN.finditer(clean):
        if m.group(0) == "{":
            stack.append(m.start())
        elif stack:
            pairs[stack.pop()] = m.start()
    return pairs


def find_matching_paren(clean: str, open_idx: int) -> int:
    """Given index of `(`, return index of matching `)` or -1."""
    depth = 0
    for idx in range(open_idx, len(clean)):
        ch = clean[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return idx
    return -1


RX_FUNC_OR_INIT = re.compile(
    r"\b(?:func\s+\w+|init\s*[?!]?\s*\(|subscript\s*\(|var\s+body\s*:\s*some\s+View)"
)


RX_SWIFTUI_BODY = re.compile(
    r"\bvar\s+body\s*:\s*some\s+View\b|\bfunc\s+body\s*\([^)]*\)\s*->\s*some\s+View\b"
)


RX_SCROLL_DID_SCROLL = re.compile(r"\bfunc\s+scrollViewDidScroll\s*\([^)]*\)")


RX_LAYOUT_SUBVIEWS = re.compile(r"\bfunc\s+layoutSubviews\s*\(\s*\)")


RX_DRAW_METHOD = re.compile(
    r"\bfunc\s+draw\s*\(\s*(?:_\s+\w+\s*:\s*CGRect|in\s+\w+\s*:\s*CGContext|"
    r"at\s+\w+\s*:\s*CGPoint\s*,\s*in\s+\w+\s*:\s*CGContext|"
    r"layout\s*:\s*Text\.Layout\s*,\s*in\s+\w+\s*:\s*inout\s+GraphicsContext)\s*\)"
)


RX_LAZY_LIST_CONTAINER = re.compile(
    r"\b(?:ForEach|List|LazyVStack|LazyHStack|LazyVGrid|LazyHGrid)\b"
)


def _find_header_brace(clean: str, start: int, max_gap: int = 240) -> int:
    """Find the opening `{` of a declaration starting after `start`.

    Handles trailing `where ...`, `throws`, `async`, and multiline signatures,
    while rejecting protocol requirements (no `{` before next declaration or `;`).
    """
    end = min(len(clean), start + max_gap)
    i = start
    paren = 0
    angle = 0
    while i < end:
        ch = clean[i]
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren = max(0, paren - 1)
        elif ch == "<":
            angle += 1
        elif ch == ">":
            angle = max(0, angle - 1)
        elif paren == 0 and angle == 0:
            if ch == "{":
                return i
            if ch == ";":
                return -1
        i += 1
    return -1


def find_decl_blocks(
    clean: str, pairs: dict[int, int], pattern: re.Pattern[str]
) -> list[tuple[int, int]]:
    """Return list of (brace_open, brace_close) for every declaration matching `pattern`."""
    blocks: list[tuple[int, int]] = []
    for m in pattern.finditer(clean):
        brace = _find_header_brace(clean, m.end())
        if brace != -1 and brace in pairs:
            close = pairs[brace]
            # Exclude protocol requirements like `var body: some View { get }`.
            inner = clean[brace + 1 : close].strip()
            if inner in ("get", "get set", "set get"):
                continue
            blocks.append((brace, close))
    return blocks


def find_container_blocks(
    clean: str, pairs: dict[int, int]
) -> list[tuple[int, int]]:
    """Return (brace_open, brace_close) for ForEach/List/LazyVStack/... closures."""
    blocks: list[tuple[int, int]] = []
    n = len(clean)
    for m in RX_LAZY_LIST_CONTAINER.finditer(clean):
        # Skip type annotations like `: List<...>` or member access `.List`
        if m.start() > 0 and clean[m.start() - 1] in (".", ":"):
            continue
        i = m.end()
        # Skip optional generic arguments `<...>`
        while i < n and clean[i] in " \t":
            i += 1
        if i < n and clean[i] == "<":
            depth = 1
            i += 1
            while i < n and depth > 0:
                if clean[i] == "<":
                    depth += 1
                elif clean[i] == ">":
                    depth -= 1
                i += 1
            while i < n and clean[i] in " \t":
                i += 1
        # Optional `(...)` initializer argument list
        if i < n and clean[i] == "(":
            close_p = find_matching_paren(clean, i)
            if close_p == -1:
                continue
            i = close_p + 1
        # Skip whitespace/newlines up to trailing closure `{`
        while i < n and clean[i] in " \t\r\n":
            i += 1
        if i < n and clean[i] == "{" and i in pairs:
            blocks.append((i, pairs[i]))
    return blocks


def find_func_scopes(clean: str, pairs: dict[int, int]) -> list[tuple[int, int]]:
    """Return (brace_open, brace_close) for every func / init / subscript / body."""
    return find_decl_blocks(clean, pairs, RX_FUNC_OR_INIT)


def enclosing_scope(
    scopes: list[tuple[int, int]],
    pairs: dict[int, int],
    offset: int,
    clean: str,
) -> tuple[int, int]:
    """Return the innermost function scope containing `offset`, else innermost brace block, else nearby lines."""
    best: tuple[int, int] | None = None
    for s0, s1 in scopes:
        if s0 < offset < s1:
            if best is None or (s1 - s0) < (best[1] - best[0]):
                best = (s0, s1)
    if best is not None:
        return best
    # Fallback: innermost brace pair enclosing offset
    for b0, b1 in pairs.items():
        if b0 < offset < b1:
            if best is None or (b1 - b0) < (best[1] - best[0]):
                best = (b0, b1)
    if best is not None:
        return best
    # Fallback: +/- 12 lines around offset
    lo = max(0, offset - 400)
    hi = min(len(clean), offset + 600)
    return (lo, hi)


RX_DISPLAYLINK = re.compile(r"\bCADisplayLink\s*\(")


RX_PREF_FRAMERATE_ASSIGN = re.compile(r"\.\s*preferredFrameRateRange\s*=")


RX_FORMATTER = re.compile(
    r"\b(?:DateFormatter|NumberFormatter|ISO8601DateFormatter|ByteCountFormatter|NSRegularExpression)\s*\("
)


RX_STATIC_DECL = re.compile(r"\bstatic\s+(?:let|var)\b")


RX_SYNC_IO = re.compile(
    r"\bData\s*\(\s*contentsOf:"
    r"|\bString\s*\(\s*contentsOf:"
    r"|\bFileManager\.default\.contents\s*\(\s*atPath:"
    r"|\bJSONDecoder\s*\(\s*\)\s*\.decode\b"
    r"|\bsqlite3_(?:open|open_v2|step|exec|prepare_v2)\s*\("
)


RX_THREAD_SLEEP = re.compile(r"\bThread\.sleep\b")


RX_POSIX_SLEEP = re.compile(r"(?<![.\w])(?:u?sleep)\s*\(")


RX_INLINE_SEMA_WAIT = re.compile(r"\bDispatchSemaphore\s*\([^)]*\)\s*\.wait\s*\(\s*\)")


RX_VAR_WAIT = re.compile(r"\b([A-Za-z_]\w*)\s*\.wait\s*\(\s*\)")


RX_HAS_SEMAPHORE = re.compile(r"\bDispatchSemaphore\b")


RX_TIMED_WAIT = re.compile(r"\b([A-Za-z_]\w*)\s*\.\s*wait\s*\(\s*(?:wallTimeout|timeout)\s*:")


RX_DISPATCH_WAIT_BINDING = re.compile(
    r"\b(?:let|var)\s+([A-Za-z_]\w*)\s*(?::\s*(?:Dispatch\.)?Dispatch(?:Semaphore|Group)\b"
    r"|=\s*(?:Dispatch\.)?Dispatch(?:Semaphore|Group)\s*\()"
)


RX_INLINE_TIMED_WAIT = re.compile(r"\bDispatch(?:Semaphore|Group)\s*\(")


RX_SEMA_NAME = re.compile(r"(?:sema|semaphore)", re.IGNORECASE)


RX_HOTPATH_THRASH = re.compile(
    r"\bintrinsicContentSize\b"
    r"|\bsizeThatFits\s*\("
    r"|\blayoutIfNeeded\s*\(\s*\)"
    r"|\.\s*convert\s*\("
    r"|(?<![.\w])convert\s*\([^)\n]*\b(?:to|from)\s*:"
)


RX_BOUNDS_CACHE_GUARD = re.compile(
    r"(?:"
    r"\bguard\b[^;\n{]*\bbounds(?:\.(?:size|width|height))?\b[^;\n{]*(?:!=|>=|>)[^;\n{]*\belse\s*\{\s*return\b"
    r"|\bif\b[^;\n{]*\bbounds(?:\.(?:size|width|height))?\b[^;\n{]*(?:==|<)[^;\n{]*\{\s*return\b"
    r")"
)


RX_OPQUEUE = re.compile(r"\bOperationQueue\s*\(\s*\)")


RX_MAX_CONCURRENT = re.compile(r"\bmaxConcurrentOperationCount\s*=")


RX_BLUR_OR_SHADOW = re.compile(r"\.\s*blur\s*\(\s*radius\s*:|\.\s*shadow\s*\(")


RX_COMPOSITING_MITIGATION = re.compile(
    r"\.\s*(?:drawingGroup|compositingGroup)\s*\(|\bshadowPath\b"
)


RX_HEAVY_GRAPHICS = re.compile(
    r"\b(?:UIGraphicsImageRenderer|CGContext|CIContext)\s*\("
)


RX_SCROLL_POSITION_ID_TYPE = re.compile(r"\bScrollPosition\s*\([^)]*\bidType\s*:")


# Rules 12-15: 120 fps GPU-motion & animation rules
RX_SOME_VIEW_DECL = re.compile(
    r"\b(?:var\s+[A-Za-z_]\w*\s*:\s*some\s+View\b"
    r"|func\s+[A-Za-z_]\w*\s*(?:<[^>]*>)?\s*\([^)]*\)\s*->\s*some\s+View\b)"
)


RX_TYPE_DECL = re.compile(
    r"\b(?:struct|class|extension)\s+([A-Za-z_]\w*)\b"
)


RX_SWIFTUI_MASK = re.compile(r"\.\s*mask\s*(?:\(|\{)")


RX_UPPER_IDENT_BEFORE = re.compile(r"\b[A-Z]\w*\s*$")


RX_ANIMATED_VIEW_SIGNAL = re.compile(
    r"\bScrollView\b|\bForEach\b|\bList\b|\bLazy(?:VStack|HStack|VGrid|HGrid)\b"
    r"|\.\s*animation\s*\(|\bwithAnimation\b|\.\s*transition\s*\("
    r"|\b(?:Drag|Magnif\w*|Rotation|LongPress|SpatialTap|Simultaneous|Sequence|Exclusive)?Gesture\b"
    r"|\.\s*(?:gesture|simultaneousGesture|highPriorityGesture)\s*\("
    r"|\.\s*onScrollGeometryChange\b|\bAnimatable\b|\bSpringValue\b|\bCardDeck\b"
    r"|\.\s*scaleEffect\s*\(|\.\s*offset\s*\("
)


RX_GLASS_EFFECT = re.compile(r"\.\s*glassEffect\s*\(")


RX_FRAME_MODIFIER = re.compile(r"\.\s*frame\s*\(")


RX_FRAME_DYNAMIC_TOKEN = re.compile(
    r"\?\s*[^:?]+\s*:"
    r"|\.\s*value\b"
    r"|\b(?:progress|drag|zoom|pinch|lift|scroll|flight|animat\w*|translation|velocity|fraction|percent)\b",
    re.IGNORECASE,
)


RX_STATE_OR_BINDING_VAR = re.compile(r"@(?:State|Binding)\b[^\n;]*\bvar\s+([A-Za-z_]\w*)\b")


RX_GESTURE_OR_ANIM_CONTEXT = re.compile(
    r"\bDragGesture\b|\bGesture\b|\.\s*onChanged\b|\bwithAnimation\b|\.\s*animation\s*\("
)


RX_CONTINUOUS_PROGRESS_READ = re.compile(
    r"(?:"
    r"\b(?:zoom|flip|position|lift|dropX|dropY|flick|lookFade|pane|word|drag|scroll|flight|progress|spring|motion)\s*\.\s*value\b"
    r"|\b(?:scrollProgress|flightProgress|zoomProgress|pinchProgress|dragProgress|gestureProgress"
    r"|swipeProgress|pullProgress|drawerProgress|revealProgress|transitionProgress|phoneChromeProgress"
    r"|dragOffset|scrollOffset|contentOffset|panOffset|flightOffset|pinchScale|dragTranslation)\b"
    r")(?!\s*:)"
)


RX_ANIMATABLE_CONFORMANCE = re.compile(r":\s*[^{]*\bAnimatable\b")


RX_ANIMATABLE_DATA = re.compile(r"\bvar\s+animatableData\b")


RX_ANIMATABLE_THRASH = re.compile(r"\.\s*(?:frame|padding|mask|blur|glassEffect)\s*(?:\(|\{)")


def find_type_blocks(
    clean: str, pairs: dict[int, int]
) -> list[tuple[str, int, int, int, int]]:
    """Return (type_name, decl_start, header_end, brace_open, brace_close) for struct/class/extension."""
    blocks: list[tuple[str, int, int, int, int]] = []
    for m in RX_TYPE_DECL.finditer(clean):
        brace = _find_header_brace(clean, m.end(), max_gap=320)
        if brace != -1 and brace in pairs:
            blocks.append((m.group(1), m.start(), brace, brace, pairs[brace]))
    return blocks


def _enclosing_type(
    type_blocks: list[tuple[str, int, int, int, int]], offset: int
) -> tuple[str, int, int, int, int] | None:
    best: tuple[str, int, int, int, int] | None = None
    for tb in type_blocks:
        if tb[3] < offset < tb[4]:
            if best is None or (tb[4] - tb[3]) < (best[4] - best[3]):
                best = tb
    return best


def _strip_nested_braces(text: str) -> str:
    """Replace `{ ... }` sub-blocks inside a snippet with spaces so chained modifiers stay flat."""
    out: list[str] = []
    depth = 0
    for ch in text:
        if ch == "{":
            depth += 1
            out.append(" ")
        elif ch == "}":
            depth = max(0, depth - 1)
            out.append(" ")
        elif depth == 0:
            out.append(ch)
        else:
            out.append("\n" if ch == "\n" else " ")
    return "".join(out)


def find_callback_closures(
    clean: str, pairs: dict[int, int], b0: int, b1: int
) -> list[tuple[int, int]]:
    """Find non-rendering callback/event closures inside a SwiftUI body `(b0, b1)`."""
    closures: list[tuple[int, int]] = []
    n = min(len(clean), b1)
    for m in RX_CALLBACK_MODIFIER.finditer(clean, b0 + 1, b1):
        i = m.end()
        # Allow optional `(...)` parameter list(s) and trailing closures like `action: { ... }`
        for _ in range(3):
            while i < n and clean[i] in " \t\r\n":
                i += 1
            if i < n and clean[i] == "(":
                close_p = find_matching_paren(clean, i)
                if close_p == -1 or close_p >= b1:
                    break
                # Any `{ ... }` inside the parenthesized argument list (e.g. `action: { ... }`) is a callback too.
                for brace_open, brace_close in pairs.items():
                    if i < brace_open < close_p and brace_close < close_p:
                        closures.append((brace_open, brace_close))
                i = close_p + 1
            else:
                break
        while i < n and clean[i] in " \t\r\n":
            i += 1
        if i < n and clean[i] == "{" and i in pairs and pairs[i] < b1:
            closures.append((i, pairs[i]))
            # Handle chained trailing closures like `.onScrollGeometryChange(...) { ... } action: { ... }`
            j = pairs[i] + 1
            while j < n:
                while j < n and clean[j] in " \t\r\n":
                    j += 1
                lbl = re.match(r"[A-Za-z_]\w*\s*:\s*\{", clean[j:n])
                if lbl:
                    b_open = j + lbl.end() - 1
                    if b_open in pairs and pairs[b_open] < b1:
                        closures.append((b_open, pairs[b_open]))
                        j = pairs[b_open] + 1
                        continue
                break
    return closures


def _line_text(lines: list[str], line_no: int) -> str:
    return " ".join(lines[line_no - 1].split())


def _preceded_by(clean: str, pos: int, keyword: str) -> bool:
    """True if `keyword` (e.g. `await` or `func`) immediately precedes `pos` on the same statement."""
    prefix = clean[max(0, pos - 40) : pos]
    return re.search(rf"\b{keyword}\s+(?:[\w.?!]+\s*)*$", prefix) is not None


def _in_any_block(offset: int, blocks: list[tuple[int, int]]) -> bool:
    return any(b0 < offset < b1 for b0, b1 in blocks)


# Type names declared main-actor anywhere in the scanned tree (filled by scan_codebase before the scan), so an
# `extension Foo` in another file knows Foo is a View or a @MainActor class.
MAIN_TYPES: set[str] = set()


# The current file's own main-actor types (scan_text sets it, so a file scanned alone knows them too).
LOCAL_MAIN_TYPES: set[str] = set()


MAIN_CONFORMANCES = re.compile(
    r"\b(?:View|ViewModifier|App|Scene|UIViewRepresentable|UIViewControllerRepresentable|PreviewProvider)\b"
)


UIKIT_SUPERCLASS = re.compile(r"^\s*(?:UIKit\.)?UI\w*(?:View|Controller|Cell|Window|Control|Button|Label|Responder)\b")


RX_TYPE_KW = re.compile(r"\b(struct|class|enum|extension|actor|protocol)\s+([A-Za-z_][\w.]*)")


RX_DECL_KW = re.compile(r"\b(?:func\s+[^\s(<]+|init\s*[?!]?\s*[(<]|deinit\b|subscript\s*[(<])")


RX_ACCESSOR = re.compile(r"\b(?:get|set|didSet|willSet|_modify|_read)\s*(?:\(\s*\w*\s*\))?\s*$")


RX_ATTR_LINE = re.compile(r"^\s*(?:@\w+(?:\([^)]*\))?\s*)+$")


NOT_TYPE_NAMES = frozenset({"func", "var", "let", "subscript", "init", "case", "Type", "Protocol"})


_ARGS = r"(?:\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))"


RX_OFF_MAIN_CLOSURE = re.compile(
    rf"(?:\bTask\s*\.\s*detached\s*{_ARGS}?"
    rf"|\.\s*addTask(?:UnlessCancelled)?\s*{_ARGS}?"
    rf"|\bDispatchQueue\s*\.\s*global\s*{_ARGS}\s*\.\s*async\w*\s*{_ARGS}?"
    rf"|\b(?!main\b)\w+\s*\.\s*async(?:After)?\s*(?:\(\s*(?:execute|group|flags|qos|deadline)(?:[^()]|\([^()]*\))*\))?"
    rf"|\bThread\s*(?:\.\s*detachNewThread\s*)?{_ARGS}?"
    r")\s*$"
)


RX_MAIN_CLOSURE = re.compile(
    rf"(?:\bMainActor\s*\.\s*(?:run|assumeIsolated)\s*{_ARGS}?"
    rf"|\bDispatchQueue\s*\.\s*main\s*\.\s*async\w*\s*{_ARGS}?"
    r")\s*$"
)


RX_CLOSURE_ATTR = re.compile(r"\{\s*(?:\[[^\]]*\]\s*)?@(MainActor|Sendable|concurrent)\b")


def _header_tail(clean: str, b: int) -> str:
    """Text from the previous `{`, `}` or `;` up to the `{` at `b`."""
    start = max(clean.rfind("{", 0, b), clean.rfind("}", 0, b), clean.rfind(";", 0, b)) + 1
    return clean[start:b]


def _statement_prefix(tail: str, kw_pos: int) -> str:
    """The decl's own text: its line plus the attribute-only lines right above it (`@MainActor` on its own line)."""
    line_start = tail.rfind("\n", 0, kw_pos) + 1
    attrs: list[str] = []
    for ln in reversed(tail[:line_start].split("\n")):
        if not ln.strip():
            continue
        if RX_ATTR_LINE.match(ln):
            attrs.append(ln)
            continue
        break
    return "\n".join(reversed(attrs)) + "\n" + tail[line_start:]


def classify_type_header(prefix: str, name: str, keyword: str) -> str:
    """'main', 'actor' or 'plain' for a type declaration's header text."""
    if keyword == "actor":
        return "actor"
    if keyword == "protocol":
        return "plain"
    if re.search(r"@MainActor\b", prefix):
        return "main"
    colon = prefix.find(":", prefix.find(name) + len(name)) if name in prefix else -1
    inherits = prefix[colon + 1 :] if colon != -1 else ""
    inherits = re.split(r"\bwhere\b", inherits)[0]
    if inherits and (MAIN_CONFORMANCES.search(inherits) or (keyword == "class" and UIKIT_SUPERCLASS.match(inherits))):
        return "main"
    if keyword == "extension" and (name.split(".")[-1] in MAIN_TYPES or name.split(".")[-1] in LOCAL_MAIN_TYPES):
        return "main"
    return "plain"


def collect_main_types(src: str, clean: str | None = None) -> set[str]:
    """Names of the types a file declares main-actor (pre-pass for cross-file extensions)."""
    clean = strip_swift(src) if clean is None else clean
    names: set[str] = set()
    for m in RX_TYPE_KW.finditer(clean):
        kw, name = m.group(1), m.group(2)
        if kw == "extension" or name in NOT_TYPE_NAMES:
            continue
        brace = _find_header_brace(clean, m.end(), max_gap=400)
        if brace == -1:
            continue
        prefix = _statement_prefix(clean[: m.end()], m.start()) + clean[m.end() : brace]
        if classify_type_header(prefix, name, kw) == "main":
            names.add(name)
    return names


class Isolation:
    """Answers, for an offset in one file, whether code there runs on the main actor, and whether a value built
    there is cached. Lexical only: closures inherit their context unless they are detached, @Sendable, a task-group
    child or a non-main queue's block."""

    def __init__(self, clean: str, pairs: dict[int, int]):
        self.clean = clean
        self.pairs = pairs
        self.opens = sorted(pairs)
        self._kind: dict[int, tuple[str, str]] = {}
        # parent brace of each brace (the innermost block that contains it), for O(depth) lookups
        self.parent: dict[int, int | None] = {}
        stack: list[int] = []
        for b in self.opens:
            while stack and pairs[stack[-1]] < b:
                stack.pop()
            self.parent[b] = stack[-1] if stack else None
            stack.append(b)

    def type_braces(self) -> list[int]:
        """Opening braces of every type declaration (struct/class/enum/extension/actor) in the file."""
        if not hasattr(self, "_types"):
            found = []
            for m in RX_TYPE_KW.finditer(self.clean):
                if m.group(2) in NOT_TYPE_NAMES:
                    continue
                b = _find_header_brace(self.clean, m.end(), max_gap=400)
                if b != -1 and b in self.pairs and self.kind(b)[0] == "type":
                    found.append(b)
            self._types = sorted(set(found))
        return self._types

    def enclosing(self, offset: int) -> list[int]:
        """Opening-brace offsets enclosing `offset`, innermost first."""
        i = bisect.bisect_left(self.opens, offset) - 1
        b = self.opens[i] if i >= 0 else None
        while b is not None and self.pairs[b] <= offset:
            b = self.parent[b]
        out: list[int] = []
        while b is not None:
            out.append(b)
            b = self.parent[b]
        return out

    def kind(self, b: int) -> tuple[str, str]:
        """(kind, flag) of the block opening at `b`: ('type', main|actor|plain), ('decl', main|off|plain|static…),
        ('computed', …), ('accessor', ''), ('closure', main|off|inherit)."""
        if b in self._kind:
            return self._kind[b]
        clean = self.clean
        tail = _header_tail(clean, b)
        result: tuple[str, str]
        tm = None
        for m in RX_TYPE_KW.finditer(tail):
            if m.group(2) not in NOT_TYPE_NAMES:
                tm = m
        dm = None
        for m in RX_DECL_KW.finditer(tail):
            dm = m
        vm = None
        for m in re.finditer(r"\bvar\s+\w+\s*:", tail):
            vm = m
        if tm is not None and (dm is None or dm.start() < tm.start()) and (vm is None or vm.start() < tm.start()):
            prefix = _statement_prefix(tail, tm.start())
            result = ("type", classify_type_header(prefix, tm.group(2), tm.group(1)))
        elif dm is not None and (vm is None or vm.start() < dm.start()):
            prefix = _statement_prefix(tail, dm.start())
            if re.search(r"\bnonisolated\b|@concurrent\b", prefix):
                flag = "off"
            elif re.search(r"@MainActor\b", prefix):
                flag = "main"
            else:
                flag = "plain"
            static = "static" if re.search(r"\b(?:static|class)\s+(?:\w+\s+)*func\b", prefix) else ""
            result = ("decl", flag + ("|" + static if static else ""))
        elif vm is not None and not re.search(r"(?<![=!<>])=(?![=>])", tail[vm.end():]):
            prefix = _statement_prefix(tail, vm.start())
            flag = "off" if re.search(r"\bnonisolated\b", prefix) else ("main" if "@MainActor" in prefix else "plain")
            result = ("computed", flag)
        elif RX_ACCESSOR.search(tail):
            result = ("accessor", "")
        else:
            attr = RX_CLOSURE_ATTR.match(clean, b)
            if attr is not None and attr.group(1) == "MainActor":
                result = ("closure", "main")
            elif attr is not None:
                result = ("closure", "off")
            elif RX_OFF_MAIN_CLOSURE.search(tail):
                result = ("closure", "off")
            elif RX_MAIN_CLOSURE.search(tail):
                result = ("closure", "main")
            else:
                result = ("closure", "inherit")
        self._kind[b] = result
        return result

    def is_main(self, offset: int) -> bool:
        for b in self.enclosing(offset):
            kind, flag = self.kind(b)
            if kind == "closure":
                if flag == "off":
                    return False
                if flag == "main":
                    return True
                continue
            if kind in ("decl", "computed"):
                f = flag.split("|")[0]
                if f == "off":
                    return False
                if f == "main":
                    return True
                continue
            if kind == "accessor":
                continue
            return flag == "main"  # type: its own isolation; a nested type does not inherit the outer one
        return False

    def type_of(self, offset: int) -> tuple[int, str] | None:
        for b in self.enclosing(offset):
            kind, flag = self.kind(b)
            if kind == "type":
                return b, flag
        return None

    def is_cached(self, offset: int, depth: int = 0) -> bool:
        """True when a value built at `offset` is built once: a static/global stored property's initializer, a
        stored `let`/`lazy var` of a class or actor (or a non-View struct), or a static func that only such
        initializers call."""
        clean = self.clean
        pos = offset
        while True:
            enc = self.enclosing(pos)
            if not enc:
                return self._stored_statement(pos, view_type=False)
            b = enc[0]
            kind, flag = self.kind(b)
            if kind == "type":
                tail_view = flag == "main" and bool(re.search(r"\bstruct\b", _header_tail(clean, b)))
                return self._stored_statement(pos, view_type=tail_view, block_start=b)
            if kind == "closure":
                close = self.pairs[b]
                if re.match(r"\s*\(\s*\)", clean[close + 1 : close + 12]):
                    pos = b  # an immediately-run initializer closure: judge the statement it initializes
                    continue
                return False
            if kind == "decl" and depth < 2:
                tail = _header_tail(clean, b)
                fm = re.search(r"\bfunc\s+(\w+)", tail)
                if fm and "static" in flag or (fm and self.type_of(b) is None):
                    name = fm.group(1)
                    uses = [
                        m.start()
                        for m in re.finditer(rf"(?<![\w]){re.escape(name)}\s*\(", clean)
                        if not re.search(r"\bfunc\s+$", clean[max(0, m.start() - 12) : m.start()])
                    ]
                    if uses and all(self.is_cached(u, depth + 1) for u in uses):
                        return True
            return False

    def _stored_statement(self, pos: int, view_type: bool, block_start: int = -1) -> bool:
        clean = self.clean
        start = max(clean.rfind("{", block_start + 1 if block_start >= 0 else 0, pos), clean.rfind("}", 0, pos),
                    clean.rfind(";", 0, pos), block_start) + 1
        stmt = clean[start:pos]
        # the last declaration in the statement prefix
        dm = None
        for m in re.finditer(r"\b(let|var)\s+\w+[^=\n]*=", stmt):
            dm = m
        if dm is None:
            return False
        decl_line_start = stmt.rfind("\n", 0, dm.start()) + 1
        mods = stmt[decl_line_start : dm.start()]
        if re.search(r"\b(?:static|class)\b", mods) or block_start < 0:
            return True
        if view_type:
            return False  # a View's stored property is rebuilt with every View value (every parent body)
        if dm.group(1) == "let" or re.search(r"\blazy\b", mods):
            return True
        return dm.group(1) == "var"


RX_LOW_PRIORITY_MAIN_TASK = re.compile(
    r"\bTask(?:\s*\.\s*detached)?\s*\(\s*priority:\s*\.(?:utility|background|low|medium)\s*\)\s*\{\s*(?:\[[^\]]*\]\s*)?@MainActor\b"
)


FORMATTER_TYPES = (
    r"(?:DateFormatter|NumberFormatter|ISO8601DateFormatter|RelativeDateTimeFormatter|DateComponentsFormatter"
    r"|DateIntervalFormatter|ByteCountFormatter|ListFormatter|MeasurementFormatter|PersonNameComponentsFormatter"
    r"|NSRegularExpression|NSDataDetector)"
)


RX_FORMATTER_ANY = re.compile(rf"(?<![.\w])(?:Foundation\s*\.\s*)?{FORMATTER_TYPES}\s*\(")


RX_REGEX_BUILD = re.compile(
    r"(?<![.\w])Regex\s*(?:<[^>\n]*>)?\s*\((?!\s*\))|(?<![.\w])Regex\s*(?:<[^>\n]*>)?\s*\{"
    r"|\.\s*(?:replacing|replace|firstMatch|wholeMatch|prefixMatch|matches|contains|split|trimmingPrefix|ranges"
    r"|starts)\s*\(\s*(?:of\s*:\s*|separator\s*:\s*|with\s*:\s*)?#?/(?![/*\s])"
    r"|=\s*#?/(?![/*=\s])[^\n]*?[^\\\s]/(?=\s*(?:$|[\n;)]))"
)


CODERS = r"(?:JSONDecoder|JSONEncoder|PropertyListDecoder|PropertyListEncoder)"


RX_INLINE_CODER = re.compile(rf"\b{CODERS}\s*\(\s*\)\s*\.\s*(?:decode|encode)\s*\(")


RX_CODER_BINDING = re.compile(
    rf"\b(?:let|var)\s+(\w+)\s*(?::\s*{CODERS}\b[?!]?\s*(?:=|$|[\n;,)])|(?::\s*[\w.]+\s*)?=\s*{CODERS}\s*\()",
    re.M,
)


RX_SERIALIZATION = re.compile(
    r"\bJSONSerialization\s*\.\s*(?:jsonObject|data)\s*\(|\bPropertyListSerialization\s*\.\s*(?:propertyList|data)\s*\("
)


FILE_MANAGER_METHODS = (
    r"(?:contents|contentsOfDirectory|subpathsOfDirectory|enumerator|attributesOfItem|fileExists|"
    r"createDirectory|createFile|removeItem|copyItem|moveItem|replaceItemAt)"
)


RX_BLOCKING_IO = re.compile(
    rf"\b(?:Data|String)\s*\(\s*(?:contentsOf|contentsOfFile)\s*:|\bFileWrapper\s*\(\s*url\s*:"
    rf"|\.\s*write\s*\(\s*to\s*:"
    rf"|\bFileManager\s*(?:\.\s*default|\(\s*\))\s*\.\s*{FILE_MANAGER_METHODS}\s*\("
    rf"|\bFileHandle\s*\(\s*for(?:ReadingFrom|WritingTo|Updating|(?:Reading|Writing|Updating)AtPath)\s*:"
    rf"|\bSecItem(?:Add|CopyMatching|Update|Delete)\s*\("
    rf"|\bAVSpeechSynthesisVoice\s*\.\s*speechVoices\s*\("
    rf"|\bAVSpeechSynthesizer\s*\("
    rf"|\bMPRemoteCommandCenter\s*\.\s*shared\s*\("
)


RX_FILE_MANAGER_BINDING = re.compile(
    r"\b(\w+)\s*(?::\s*(?:Foundation\s*\.\s*)?FileManager\b"
    r"|=\s*(?:Foundation\s*\.\s*)?FileManager\s*(?:\.\s*default\b|\(\s*\)))"
)


GRDB_WRITER = r"(?:GRDB\s*\.\s*)?(?:DatabaseWriter|DatabaseQueue|DatabasePool)"


RX_GRDB_WRITER = re.compile(
    rf"\b(\w+)\s*(?::\s*\(?(?:any\s+)?{GRDB_WRITER}\b"
    rf"|=\s*(?:try[?!]?\s+)?{GRDB_WRITER}\s*\()"
)


def blocking_work_sites(clean: str) -> set[int]:
    sites = {m.start() for m in RX_BLOCKING_IO.finditer(clean)}
    for binding, methods, end in (
        (RX_FILE_MANAGER_BINDING, FILE_MANAGER_METHODS, r"\("),
        (RX_GRDB_WRITER, r"(?:write|writeWithoutTransaction|writeInTransaction)", r"[({]"),
    ):
        names = sorted({m.group(1) for m in binding.finditer(clean)})
        if names:
            receivers = "|".join(map(re.escape, names))
            calls = rf"(?<![.\w])(?:self\s*\.\s*)?(?:{receivers})\s*[?!]?\s*\.\s*{methods}\s*{end}"
            sites.update(m.start() for m in re.finditer(calls, clean))
    return sites


RX_DISPLAYLINK_CTOR = re.compile(r"\bCADisplayLink\s*\(")


RX_TIMELINE_ANIMATION = re.compile(r"\bTimelineView\s*\(\s*\.animation\b")


RX_FAST_TIMER = re.compile(
    r"\bTimer\s*\.\s*(?:scheduledTimer\s*\(\s*withTimeInterval|publish\s*\(\s*every)\s*:\s*(0?\.0\d*|1\s*/\s*(?:[3-9]\d|1[0-2]\d))\b"
)


RX_ENV_WRITE = re.compile(r"\.\s*environment\s*\(\s*\\\s*\.\s*\w+\s*,")


# Class name -> superclass name for every class in the scanned tree (filled by scan_codebase), so a rule can ask
# whether a type is a UIView / CALayer / UIViewController subclass however deep its own hierarchy goes.
CLASS_SUPER: dict[str, str] = {}


LOCAL_CLASS_SUPER: dict[str, str] = {}


# `Type.func` names of static helpers anywhere in the tree whose body rasterizes (MapPlates.image), so a call to one
# from layout counts as rasterizing there.
RASTER_HELPERS: set[str] = set()


LOCAL_RASTER_HELPERS: set[str] = set()


# decode-in-progress-callback: funcs anywhere in the tree that read a file or decode JSON/plists (themselves or
# through a same-file call). scan_codebase fills it up front; a file scanned alone (selftest) uses its own.
DECODING_FUNCS: set[str] = set()


RX_DECODE_SITE = re.compile(
    r"\bJSONDecoder\s*\(\s*\)\s*\.\s*decode\s*\(|\b\w*[dD]ecoder\s*\.\s*decode\s*\("
    r"|\bPropertyListDecoder\s*\(\s*\)\s*\.\s*decode\s*\(|\bJSONSerialization\s*\.\s*jsonObject\s*\("
    r"|\bPropertyListSerialization\s*\.\s*propertyList\s*\("
    r"|\b(?:Data|String|NSData|NSString|NSDictionary|NSArray)\s*\(\s*contentsOf(?:File)?\s*:"
    r"|\.\s*contents\s*\(\s*atPath\s*:|\bFileHandle\s*\(\s*forReadingFrom\s*:"
)


RX_PROGRESS_FUNC = re.compile(r"\bfunc\s+(report|report(?:Progress|Tick|Bytes|Received)\w*|\w*[pP]rogress\w*)\s*[<(]")


RX_PROGRESS_CLOSURE = re.compile(r"\b(progress|onProgress|progressHandler|reportProgress)\s*:\s*\{")


RX_ANY_CALL = re.compile(r"(?<![\w])([A-Za-z_]\w*)\s*\(")


def _func_spans(clean: str, pairs: dict[int, int]) -> dict[str, list[tuple[int, int]]]:
    funcs: dict[str, list[tuple[int, int]]] = {}
    for m in re.finditer(r"\bfunc\s+(\w+)", clean):
        b = _find_header_brace(clean, m.end(), max_gap=600)
        if b != -1 and b in pairs:
            funcs.setdefault(m.group(1), []).append((b, pairs[b]))
    return funcs


# Names too common to follow across files by name alone (the standard library's, and the house's generic verbs).
DECODE_NAME_STOPLIST = frozenset(
    "map flatMap compactMap filter reduce forEach first last contains sorted append insert remove removeAll send yield"
    " apply update run start stop load reload get set value decode encode callAsFunction description".split()
)


def collect_decoding_funcs(clean: str, pairs: dict[int, int]) -> set[str]:
    """Names of this file's funcs that read a file or decode, directly or through another func of this file."""
    funcs = _func_spans(clean, pairs)
    decoding = {n for n, spans in funcs.items() if any(RX_DECODE_SITE.search(clean, b0, b1) for b0, b1 in spans)}
    grew = True
    while grew:
        grew = False
        for name, spans in funcs.items():
            if name in decoding:
                continue
            if any(c.group(1) in decoding for b0, b1 in spans for c in RX_ANY_CALL.finditer(clean, b0 + 1, b1)):
                decoding.add(name)
                grew = True
    return decoding


def scan_progress_decode(clean: str, pairs: dict[int, int], add_hit) -> None:
    """decode-in-progress-callback: from each progress/report callback, follow same-file calls (4 levels) and flag every
    decode or file read, and every call to a func that does one elsewhere in the tree."""
    roots: list[tuple[str, int, int]] = []
    for m in RX_PROGRESS_FUNC.finditer(clean):
        b = _find_header_brace(clean, m.end(), max_gap=600)
        if b != -1 and b in pairs:
            roots.append((m.group(1), b, pairs[b]))
    for m in RX_PROGRESS_CLOSURE.finditer(clean):
        b = m.end() - 1
        if b in pairs:
            roots.append((m.group(1) + ":", b, pairs[b]))
    if not roots:
        return
    funcs = _func_spans(clean, pairs)
    decoding = (DECODING_FUNCS or collect_decoding_funcs(clean, pairs)) - DECODE_NAME_STOPLIST

    def visit(b0: int, b1: int, chain: tuple[str, ...], depth: int) -> None:
        for d in RX_DECODE_SITE.finditer(clean, b0, b1):
            add_hit("decode-in-progress-callback", d.start(), " → ".join(chain))
        for c in RX_ANY_CALL.finditer(clean, b0 + 1, b1):
            name = c.group(1)
            if name in chain or _preceded_by(clean, c.start(), "func"):
                continue
            if name in funcs:
                if depth > 0:
                    for f0, f1 in funcs[name]:
                        if not (f0 <= b0 <= f1):
                            visit(f0, f1, chain + (name,), depth - 1)
            elif name in decoding:
                add_hit("decode-in-progress-callback", c.start(), " → ".join(chain + (name,)))

    for name, b0, b1 in roots:
        visit(b0, b1, (name,), 4)


RX_CLASS_DECL = re.compile(r"\bclass\s+([A-Z]\w*)\s*(?:<[^>{]*>)?\s*:\s*(?:UIKit\.|QuartzCore\.)?([A-Z]\w*)")


UIKIT_VIEW_ROOTS = re.compile(r"^UI\w*(?:View|Control|Label|Button|Field|Cell|Bar|Slider|Switch|Stepper)$|^UIView$")


UIKIT_VC_ROOTS = re.compile(r"^UI\w*Controller$")


LAYER_ROOTS = re.compile(r"^CA\w*Layer$")


RX_TEXT_MEASURE = re.compile(
    r"\bboundingRect\s*\(\s*with\s*:"
    r"|\bCTFramesetter\w*\s*\(|\bCTTypesetter\w*\s*\(|\bCTLineCreateWith\w*\s*\("
    r"|\.\s*size\s*\(\s*withAttributes\s*:"
    r"|\bensureLayout\s*\(\s*for\s*:"
    r"|\bsystemLayoutSizeFitting\s*\("
)


RX_ATTR_SIZE = re.compile(r"\.\s*size\s*\(\s*\)|\bNS(?:Mutable)?AttributedString\s*\(")


RX_LABEL_SIZE_FITS = re.compile(r"\.\s*sizeThatFits\s*\(\s*CGSize\s*\(")


RX_TRAILING_IDENT = re.compile(r"(?<![.\w])(\w+)\s*[?!]?\s*$")


RX_HOSTED_SIZE_FITS = re.compile(r"\bfunc\s+sizeThatFits\s*\(\s*_\s+\w+\s*:\s*ProposedViewSize\s*,\s*uiView\b")


RX_WIDTH_CACHE = re.compile(r"\w*[cC]ache\s*\[|\bCache\s*\.|\.\s*object\s*\(\s*forKey\s*:|\bHeightCacheKey\b")


RX_SELF_SIZING = re.compile(
    r"\bUICollectionLayoutListConfiguration\s*\("
    r"|\bNSCollectionLayoutDimension\s*\.\s*estimated\s*\("
    r"|\bestimatedItemSize\s*=(?!=)"
    r"|\bUICollectionViewFlowLayout\s*\.\s*automaticSize\b"
    r"|\bselfSizingInvalidation\s*=(?!=)(?!\s*\.\s*disabled\b)"
)


RX_LAYOUT_SIZE_OPEN = re.compile(r"\bNSCollectionLayoutSize\s*\(")


RX_ESTIMATED = re.compile(r"(?<![\w])\.\s*estimated\s*\(")


RX_PREFERRED_ATTRS = re.compile(r"\boverride\s+func\s+preferredLayoutAttributesFitting\s*\(")


RX_IMAGE_DECODE = re.compile(
    r"\bUIImage\s*\(\s*(?:contentsOfFile|data)\s*:|\bCGImageSourceCreateImageAtIndex\s*\("
)


RX_DECODE_PREPARED = re.compile(
    r"\b(?:preparingForDisplay|byPreparingForDisplay|prepareForDisplay|CGImageSourceCreateThumbnailAtIndex"
    r"|preparingThumbnail|kCGImageSourceShouldCacheImmediately)\b"
)


RX_RASTER = re.compile(
    r"\bUIGraphicsImageRenderer\s*\(|\bUIGraphicsBeginImageContext\w*\s*\("
    r"|\.\s*render\s*\(\s*in\s*:|\bdrawHierarchy\s*\("
    r"|(?<![.\w])ImageRenderer\s*\(|(?<![.\w])CGContext\s*\(|\bCGBitmapContextCreate\w*\s*\("
    r"|(?<![.\w])CIContext\s*\("
)


RX_CIFILTER = re.compile(r"(?<![.\w])CIFilter\s*\(")


RX_OUTPUT_IMAGE = re.compile(r"\.\s*outputImage\b")


RX_LAYOUT_FUNCS = re.compile(
    r"\bfunc\s+(?:layoutSubviews\s*\(\s*\)|layoutSublayers\s*\(|viewDidLayoutSubviews\s*\(\s*\)"
    r"|updateUIView\s*\(|updateUIViewController\s*\(|scrollViewDidScroll\s*\()"
)


RX_VIEW_LAYOUT_FUNCS = re.compile(
    r"\bfunc\s+(?:layoutSubviews\s*\(\s*\)|layoutSublayers\s*\(\s*of\b[^)]*\)|viewDidLayoutSubviews\s*\(\s*\))"
)


RX_TASK_MODIFIER = re.compile(r"\.\s*task\s*(?:\((?:[^()]|\([^()]*\))*\))?\s*\{")


RX_PARAM_CLOSURE = re.compile(r"\{\s*(?:\[[^\]]*\]\s*)?(?:\(\s*[\w\s,:_]*\)|[\w\s,_]+?)\s+in\b")


RENDER_LABELS = frozenset({
    "content", "label", "header", "footer", "overlay", "background", "placeholder", "leading", "trailing", "top",
    "bottom", "center", "detail", "sidebar", "icon", "title", "subtitle", "message", "actions", "image", "minimumValueLabel",
    "maximumValueLabel", "currentValueLabel", "primary", "secondary",
})


RX_FIXTURE = re.compile(r"(?:Demo|Fixture|Preview)s?\b")


RX_DRAW_RECT_OVERRIDE = re.compile(r"\boverride\s+(?:\w+\s+)*func\s+draw\s*\(\s*_\s+\w+\s*:\s*CGRect\s*\)")


RX_STATIC_FUNC = re.compile(r"\b(?:static|class)\s+(?:\w+\s+)*func\s+(\w+)")


RX_LOOP_OPEN = re.compile(
    r"\bfor\s+(?:case\s+)?(?:\([^)]*\)|[\w\s,_]+?)\s+in\s+([^{\n]+?)\s*\{"
    r"|\bwhile\s+[^{\n]+\{"
    r"|\.\s*(?:forEach|map|compactMap|flatMap)\s*\{"
)


RX_UIKIT_CTOR = re.compile(r"(?<![.\w])([A-Z]\w*)\s*\(")


RX_RELOAD_DATA = re.compile(r"\.\s*reloadData\s*\(\s*\)")


RX_RELOAD_DIFFABLE = re.compile(r"\.\s*(?:reloadItems|reloadSections|applySnapshotUsingReloadData)\s*\(")


RX_ID_MODIFIER = re.compile(r"\.\s*id\s*\(")


RX_RELOAD_TOKEN = re.compile(r"^\s*(?:UUID\s*\(\s*\)|Date\s*\(\s*\)|[\w.]*?\b\w*(?:reload|refresh|version|generation|token|nonce)\w*)\s*$", re.I)


RX_LIST_ROOT = re.compile(r"^(?:List|ForEach|ScrollView|Lazy(?:VStack|HStack|VGrid|HGrid))$")


RX_DRAW_HIERARCHY = re.compile(r"\bdrawHierarchy\s*\(")


RX_SNAPSHOT_VIEW = re.compile(r"\b(?:resizableS|s)napshotView\s*\(")


RX_SNAPSHOT_UPDATES = re.compile(r"\bafterScreenUpdates\s*:\s*true\b")


RX_CELL_REGISTRATION = re.compile(r"\bUICollectionView\s*\.\s*(?:Cell|Supplementary)Registration\s*<[^>\n]*>")


RX_CELL_FUNCS = re.compile(
    r"\bfunc\s+collectionView\s*\([^)]*\b(?:cellForItemAt|willDisplay)\b"
    r"|\bfunc\s+tableView\s*\([^)]*\bcellForRowAt\b"
)


RX_CELL_CONFIGURE = re.compile(r"\bfunc\s+(?:configure\w*\s*\(|apply\s*\(\s*_\s+row\b)")


RX_HOSTING_CONFIG = re.compile(r"\bUIHostingConfiguration\s*(?:<[^>\n]*>)?\s*\{")


RX_CELL_WORK = re.compile(
    r"\bawait\b|(?<![.\w])Task\s*(?:\((?:[^()]|\([^()]*\))*\))?\s*\{|\bTask\s*\.\s*detached\b"
    r"|\b(?:JSONDecoder|PropertyListDecoder)\b|\blayoutIfNeeded\s*\(\s*\)"
    r"|(?<![.\w])(?:NS(?:Mutable)?AttributedString|AttributedString)\s*\([^)\n]*\battributes\s*:"
)


RX_UIVIEW_ANIMATE = re.compile(r"\bUIView\s*\.\s*animate\s*\(")


RX_SWIFTUI_ANIMATION_ARG = re.compile(
    r"^\s*(?:\.(?:spring|smooth|snappy|bouncy|easeIn|easeOut|easeInOut|linear|interactiveSpring|default)\b|Animation\s*\.)"
)


RX_CONTEXT_ANIMATE = re.compile(r"\bcontext\s*\.\s*animate\s*[({]")


RX_FONT_LIKE = re.compile(r"\.\s*(?:font|lineLimit|minimumScaleFactor)\s*\(")


RX_FONT_CALL = re.compile(r"\.\s*font\s*\(")


RX_ANIMATION_VALUE = re.compile(r"\.\s*animation\s*\((?:[^()]|\([^()]*\))*?\bvalue\s*:\s*([\w.]+)")


RX_WITH_ANIMATION = re.compile(r"\bwithAnimation\s*(?:\((?:[^()]|\([^()]*\))*\))?\s*\{")


RX_ASSIGNED_PATH = re.compile(r"(?<![.\w])((?:self\s*\.\s*)?[a-z_]\w*(?:\s*\.\s*\w+)*)\s*(?:=(?!=)|\.\s*toggle\s*\(\s*\))")


RX_UIKIT_ANIMATION_CALL = re.compile(
    r"\bUIView\s*\.\s*(?:animate\w*|transition)\s*\(|\bUIViewPropertyAnimator\s*\("
    r"|\.\s*addAnimations\s*\{|\btransition\s*\.\s*apply\s*\("
)


RX_TEXT_BOX_WRITE = re.compile(
    r"\.\s*font\s*=(?!=)|\bpreferredMaxLayoutWidth\s*=(?!=)|\btextContainer\s*\.\s*size\s*=(?!=)"
    r"|(?<![.\w])((?:self\s*\.\s*)?\w+)\s*[?!]?\s*\.\s*(?:frame|bounds)\s*=(?!=)"
)


RX_TEXTISH_NAME = re.compile(r"^(?:label|title|text|caption|head)\w*$|\w*Label$")


RX_OWN_GEOMETRY = re.compile(
    r"(?<![.\w])(?:self\s*\.\s*)?(frame|bounds|center)\s*(?:\.\s*(?:size|origin)\b(?:\s*\.\s*\w+)?\s*)?[-+*/]?=(?!=)"
)


RX_LAYOUT_FEEDBACK = re.compile(
    r"\binvalidateIntrinsicContentSize\s*\(\s*\)"
    r"|(?<![.\w])(?:self\s*\.\s*)?setNeedsLayout\s*\(\s*\)"
    r"|(?<![.\w])(?:self\s*\.\s*)?setNeedsUpdateConstraints\s*\(\s*\)"
    r"|\bpreferredContentSize\s*=(?!=)"
    r"|(?<![.\w])(?:self\s*\.\s*)?(?:frame|bounds)\s*=(?!=)"
    r"|\bsuperview\s*\?\s*\.\s*setNeedsLayout\s*\(\s*\)"
)


def _class_chain(name: str) -> list[str]:
    chain: list[str] = []
    cur = name
    while cur and cur not in chain and len(chain) < 12:
        chain.append(cur)
        cur = LOCAL_CLASS_SUPER.get(cur) or CLASS_SUPER.get(cur, "")
    return chain


def class_family(name: str) -> str:
    """'view', 'layer', 'controller' or '' for a class (or an extended class) name, following superclasses."""
    for n in _class_chain(name.split(".")[-1]):
        if UIKIT_VIEW_ROOTS.match(n):
            return "view"
        if UIKIT_VC_ROOTS.match(n):
            return "controller"
        if LAYER_ROOTS.match(n):
            return "layer"
    return ""


def collect_class_supers(clean: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in RX_CLASS_DECL.finditer(clean)}


RASTER_TOKENS = ("UIGraphics", "render", "drawHierarchy", "ImageRenderer", "CGContext", "CGBitmapContext", "CIContext")


def has_raster_token(text: str) -> bool:
    return any(t in text for t in RASTER_TOKENS)


def collect_raster_helpers(clean: str, pairs: dict[int, int]) -> set[str]:
    """`Type.func` for static funcs whose own body rasterizes (directly)."""
    out: set[str] = set()
    if not has_raster_token(clean) or not RX_RASTER.search(clean):
        return out
    types: list[tuple[str, int, int]] = []
    for tm in RX_TYPE_KW.finditer(clean):
        if tm.group(2) in NOT_TYPE_NAMES:
            continue
        b = _find_header_brace(clean, tm.end(), max_gap=400)
        if b != -1 and b in pairs:
            types.append((tm.group(2).split(".")[-1], b, pairs[b]))
    for m in RX_STATIC_FUNC.finditer(clean):
        b = _find_header_brace(clean, m.end(), max_gap=600)
        if b == -1 or b not in pairs:
            continue
        if not RX_RASTER.search(clean, b, pairs[b]):
            continue
        owners = [t for t in types if t[1] < m.start() < t[2]]
        if owners:
            out.add(f"{min(owners, key=lambda t: t[2] - t[1])[0]}.{m.group(1)}")
    return out


def _ident_before(clean: str, pos: int) -> str | None:
    """The bare identifier ending right before `pos` (None when it is a member access or absent)."""
    m = RX_TRAILING_IDENT.search(clean[max(0, pos - 80) : pos])
    return m.group(1) if m else None


def _chain_root(clean: str, pos: int, close_to_open: dict[int, int]) -> str:
    """Walk a SwiftUI modifier chain backwards from the `.` at `pos` to its root expression's name."""
    i = pos
    for _ in range(200):
        j = i - 1
        while j >= 0 and clean[j] in " \t\r\n":
            j -= 1
        if j < 0:
            return ""
        ch = clean[j]
        if ch in ")}":
            if j not in close_to_open:
                return ""
            i = close_to_open[j]
            continue
        if ch.isalnum() or ch == "_":
            k = j
            while k >= 0 and (clean[k].isalnum() or clean[k] == "_"):
                k -= 1
            name = clean[k + 1 : j + 1]
            p = k
            while p >= 0 and clean[p] in " \t\r\n":
                p -= 1
            if p >= 0 and clean[p] == ".":
                i = p
                continue
            return name
        return ""
    return ""


def _paren_pairs(clean: str) -> dict[int, int]:
    """Map every `)` and `}` offset back to its opening `(` / `{`."""
    out: dict[int, int] = {}
    stack: list[tuple[str, int]] = []
    for m in re.finditer(r"[(){}]", clean):
        ch = m.group(0)
        if ch in "({":
            stack.append((ch, m.start()))
        elif stack:
            want = "(" if ch == ")" else "{"
            while stack and stack[-1][0] != want:
                stack.pop()
            if stack:
                out[m.start()] = stack.pop()[1]
    return out


def _closure_after(clean: str, pairs: dict[int, int], start: int, limit: int = 600) -> tuple[int, int] | None:
    """The first `{…}` block starting at or after `start` (skipping one balanced argument list)."""
    i = start
    n = min(len(clean), start + limit)
    while i < n and clean[i] in " \t\r\n":
        i += 1
    if i < n and clean[i] == "(":
        close = find_matching_paren(clean, i)
        if close == -1:
            return None
        inner = [b for b in range(i, close) if clean[b] == "{" and b in pairs]
        j = close + 1
        while j < len(clean) and clean[j] in " \t\r\n":
            j += 1
        if j < len(clean) and clean[j] == "{" and j in pairs:
            return j, pairs[j]
        if inner:
            return inner[0], pairs[inner[0]]
        return None
    if i < n and clean[i] == "{" and i in pairs:
        return i, pairs[i]
    return None


def _hit_adder(rel: str, lines: list[str], line_starts: list[int], hits: list[Hit], seen: set[tuple[str, int]]):
    def add_hit(rule_id: str, offset: int, note: str = "", force: bool = False) -> None:
        """`force`: report it although an allow-comment sits there (one whose reason the rule checked and refused)."""
        ln = offset_to_line(line_starts, offset)
        if (rule_id, ln) in seen:
            return
        if not force and is_allowed(lines, ln, rule_id):
            return
        seen.add((rule_id, ln))
        snippet = _line_text(lines, ln)
        hits.append(Hit(rule_id, rel, ln, f"{snippet}  [via {note}]" if note else snippet))

    return add_hit


# offscreen-pass: every site that mounts an offscreen pass. Runs on every file, outside the
# prefilter: a pass costs the GPU wherever it is.
RX_OFFSCREEN_SITES: tuple[tuple[str, re.Pattern], ...] = (
    # UIKit / Core Animation (`= nil`, `= []` and comparisons are not sites)
    ("mask", re.compile(r"\.\s*mask(?:View)?\s*=(?!=)(?!\s*nil\b)")),
    ("rasterize", re.compile(r"\bshouldRasterize\s*=\s*true\b")),
    ("filter", re.compile(r"\.\s*(?:filters|backgroundFilters)\s*=(?!=)(?!\s*nil\b|\s*\[\s*\])")),
    ("group-opacity", re.compile(r"\ballowsGroupOpacity\s*=\s*true\b")),
    # SwiftUI
    ("mask", re.compile(r"\.\s*mask\s*(?:\(|\{)")),
    ("shadow", re.compile(r"\.\s*shadow\s*\((?!\s*color\s*:\s*\.clear\b)(?![^)\n]*\bradius\s*:\s*0\s*[,)])")),
    ("filter", re.compile(r"\.\s*blur\s*\(\s*radius\b")),
    ("group-opacity", re.compile(r"\.\s*(?:compositingGroup|drawingGroup)\s*\(")),
    ("filter", re.compile(r"\.\s*luminanceToAlpha\s*\(")),
)


RX_SHADOW_OPACITY_SET = re.compile(r"\bshadowOpacity\s*=(?!=)(?!\s*0(?:\.0+)?(?![\d.]))")


RX_SHADOW_PATH = re.compile(r"\bshadowPath\b")


# the rules that already name a SwiftUI mask, blur or shadow in a moving view: one allow on that line, not two
OFFSCREEN_OVERLAP_RULES = frozenset({"mask-in-animated-view", "scrollview-blur-or-shadow"})


def scan_offscreen(rel: str, src: str, taken: set[int]) -> list[Hit]:
    """offscreen-pass hits in one file; `taken`: lines another offscreen rule already reports."""
    if not any(t in src for t in ("mask", "Rasterize", "ilters", "GroupOpacity", "shadow", "blur", "Group(", "luminanceToAlpha")):
        return []
    lines = src.splitlines()
    clean = strip_swift(src)
    line_starts = build_line_index(src)
    hits: list[Hit] = []
    seen: set[tuple[str, int]] = set()
    add_hit = _hit_adder(rel, lines, line_starts, hits, seen)

    def site(kind: str, offset: int) -> None:
        ln = offset_to_line(line_starts, offset)
        # reported by the other rule, or allowed under it: one reason covers the line
        if ln in taken or any(is_allowed(lines, ln, r) for r in OFFSCREEN_OVERLAP_RULES):
            return
        add_hit("offscreen-pass", offset, kind)

    for kind, rx in RX_OFFSCREEN_SITES:
        for m in rx.finditer(clean):
            # a type's static helper (`MapFade.mask(size:)`) or a declaration, not a modifier
            if kind == "mask" and "(" in m.group(0) and RX_UPPER_IDENT_BEFORE.search(clean[max(0, m.start() - 40) : m.start()]):
                continue
            site(kind, m.start())
    # a shadow with no shadowPath set anywhere in its type (UIKit finds its shape from the rendered alpha, every frame)
    if RX_SHADOW_OPACITY_SET.search(clean):
        pairs = match_braces(clean)
        types = find_type_blocks(clean, pairs)
        for m in RX_SHADOW_OPACITY_SET.finditer(clean):
            owners = [t for t in types if t[3] < m.start() < t[4]]
            t0, t1 = (max(owners, key=lambda t: t[3])[3:5]) if owners else (0, len(clean))
            if not RX_SHADOW_PATH.search(clean, t0, t1):
                site("shadow without a path", m.start())
    return hits



def _scan_text_rules(rel: str, src: str) -> list[Hit]:
    """Scan one Swift source string and return all un-suppressed hits."""
    lines = src.splitlines()
    clean = strip_swift(src)
    line_starts = build_line_index(src)
    pairs = match_braces(clean)

    func_scopes = find_func_scopes(clean, pairs)
    body_blocks = find_decl_blocks(clean, pairs, RX_SWIFTUI_BODY)
    scroll_blocks = find_decl_blocks(clean, pairs, RX_SCROLL_DID_SCROLL)
    layout_blocks = find_decl_blocks(clean, pairs, RX_LAYOUT_SUBVIEWS)
    draw_blocks = find_decl_blocks(clean, pairs, RX_DRAW_METHOD)
    container_blocks = find_container_blocks(clean, pairs)

    render_blocks = body_blocks + scroll_blocks + layout_blocks + draw_blocks
    body_and_scroll_blocks = body_blocks + scroll_blocks

    hits: list[Hit] = []
    seen: set[tuple[str, int]] = set()

    add_hit = _hit_adder(rel, lines, line_starts, hits, seen)

    # displaylink-120hz (must set .preferredFrameRateRange = within next 6 non-comment lines in scope)
    clean_lines = clean.splitlines()
    for m in RX_DISPLAYLINK.finditer(clean):
        s0, s1 = enclosing_scope(func_scopes, pairs, m.start(), clean)
        ln = offset_to_line(line_starts, m.start())
        scope_end_ln = offset_to_line(line_starts, s1)
        non_comment: list[str] = []
        for idx in range(ln - 1, min(len(clean_lines), scope_end_ln)):
            stripped = clean_lines[idx].strip()
            if stripped:
                non_comment.append(stripped)
                if len(non_comment) >= 7:  # creation line + next 6 non-comment lines
                    break
        if not any(RX_PREF_FRAMERATE_ASSIGN.search(x) for x in non_comment):
            add_hit("displaylink-120hz", m.start())

    # formatter-in-body
    for b0, b1 in render_blocks:
        for m in RX_FORMATTER.finditer(clean, b0, b1):
            ln = offset_to_line(line_starts, m.start())
            if RX_STATIC_DECL.search(clean[line_starts[ln - 1] : m.start()]):
                continue
            add_hit("formatter-in-body", m.start())

    # sync-io-in-render
    for b0, b1 in render_blocks:
        for m in RX_SYNC_IO.finditer(clean, b0, b1):
            add_hit("sync-io-in-render", m.start())

    # main-thread-block
    for m in RX_THREAD_SLEEP.finditer(clean):
        add_hit("main-thread-block", m.start())
    for m in RX_POSIX_SLEEP.finditer(clean):
        prefix = clean[max(0, m.start() - 32) : m.start()]
        if re.search(r"\b(?:func|await)\s+$", prefix):
            continue
        add_hit("main-thread-block", m.start())
    for m in RX_INLINE_SEMA_WAIT.finditer(clean):
        add_hit("main-thread-block", m.start())
    has_sema_in_file = RX_HAS_SEMAPHORE.search(clean) is not None
    for m in RX_VAR_WAIT.finditer(clean):
        if _preceded_by(clean, m.start(), "await"):
            continue
        receiver = m.group(1)
        if has_sema_in_file or RX_SEMA_NAME.search(receiver):
            # Exclude static helpers like `NoteVerseReveal.wait(...)` (already excluded by empty `()`)
            # and obvious non-semaphore types if receiver is capitalized type name.
            if receiver[0].isupper() and not RX_SEMA_NAME.search(receiver):
                continue
            add_hit("main-thread-block", m.start())

    # Timed dispatch waits: match declared dispatch receivers, plus inline constructors.
    # This lexical check does not infer receiver types through aliases or across files.
    dispatch_waiters = {m.group(1) for m in RX_DISPATCH_WAIT_BINDING.finditer(clean)}
    for m in RX_TIMED_WAIT.finditer(clean):
        if m.group(1) in dispatch_waiters:
            add_hit("timed-dispatch-wait", m.start())
    for m in RX_INLINE_TIMED_WAIT.finditer(clean):
        close = find_matching_paren(clean, m.end() - 1)
        if close != -1 and re.match(r"\s*\.\s*wait\s*\(\s*(?:wallTimeout|timeout)\s*:", clean[close + 1:]):
            add_hit("timed-dispatch-wait", m.start())

    # scroll-hotpath-thrash
    for is_layout, blocks in ((False, scroll_blocks), (True, layout_blocks)):
        for b0, b1 in blocks:
            for m in RX_HOTPATH_THRASH.finditer(clean, b0, b1):
                # Ignore `var intrinsicContentSize` property declarations if ever nested
                ln = offset_to_line(line_starts, m.start())
                line_prefix = clean[line_starts[ln - 1] : m.start()]
                if re.search(r"\b(?:var|func)\s+$", line_prefix):
                    continue
                if is_layout and RX_BOUNDS_CACHE_GUARD.search(clean[b0 : m.start()]):
                    continue
                add_hit("scroll-hotpath-thrash", m.start())

    # unbounded-opqueue
    for m in RX_OPQUEUE.finditer(clean):
        s0, s1 = enclosing_scope(func_scopes, pairs, m.start(), clean)
        if not RX_MAX_CONCURRENT.search(clean[s0:s1]):
            add_hit("unbounded-opqueue", m.start())

    # scrollview-blur-or-shadow
    if container_blocks:
        for m in RX_BLUR_OR_SHADOW.finditer(clean):
            # Find innermost container block enclosing this modifier
            innermost: tuple[int, int] | None = None
            for b0, b1 in container_blocks:
                if b0 < m.start() < b1:
                    if innermost is None or (b1 - b0) < (innermost[1] - innermost[0]):
                        innermost = (b0, b1)
            if innermost is None:
                continue
            # Also narrow to innermost brace block inside the container (e.g. row closure)
            row_start, row_end = innermost
            for b0, b1 in pairs.items():
                if row_start < b0 < m.start() < b1 < row_end:
                    if (b1 - b0) < (row_end - row_start):
                        row_start, row_end = b0, b1
            # Check within +/- 10 lines around the modifier, clamped to the row block
            ln = offset_to_line(line_starts, m.start())
            win_lo = max(row_start, line_starts[max(0, ln - 1 - 6)])
            win_hi_line = min(len(line_starts) - 1, ln - 1 + 10)
            win_hi = min(row_end, line_starts[win_hi_line] if win_hi_line > ln - 1 else row_end)
            if win_hi < m.end():
                win_hi = row_end
            if not RX_COMPOSITING_MITIGATION.search(clean[win_lo:win_hi]):
                add_hit("scrollview-blur-or-shadow", m.start())

    # graphics-context-in-render
    for b0, b1 in body_and_scroll_blocks:
        for m in RX_HEAVY_GRAPHICS.finditer(clean, b0, b1):
            ln = offset_to_line(line_starts, m.start())
            if RX_STATIC_DECL.search(clean[line_starts[ln - 1] : m.start()]):
                continue
            add_hit("graphics-context-in-render", m.start())

    # scroll-position-id-type
    for m in RX_SCROLL_POSITION_ID_TYPE.finditer(clean):
        add_hit("scroll-position-id-type", m.start())
    some_view_blocks = find_decl_blocks(clean, pairs, RX_SOME_VIEW_DECL)
    type_blocks = find_type_blocks(clean, pairs)

    # Identify Animatable types (by `: ... Animatable` conformance or `var animatableData`)
    animatable_type_names: set[str] = set()
    for name, d_start, h_end, t0, t1 in type_blocks:
        if RX_ANIMATABLE_CONFORMANCE.search(clean[d_start:h_end]):
            animatable_type_names.add(name)
        elif RX_ANIMATABLE_DATA.search(clean[t0:t1]):
            animatable_type_names.add(name)
    animatable_blocks = [
        (t0, t1) for name, _, _, t0, t1 in type_blocks if name in animatable_type_names
    ]

    # mask-in-animated-view
    if some_view_blocks:
        for m in RX_SWIFTUI_MASK.finditer(clean):
            # Exclude static type method calls like `MapFade.mask(size: ...)`
            if RX_UPPER_IDENT_BEFORE.search(clean[max(0, m.start() - 40) : m.start()]):
                continue
            # Must sit inside a SwiftUI `some View` declaration
            enclosing_vb: tuple[int, int] | None = None
            for vb0, vb1 in some_view_blocks:
                if vb0 < m.start() < vb1:
                    if enclosing_vb is None or (vb1 - vb0) < (enclosing_vb[1] - enclosing_vb[0]):
                        enclosing_vb = (vb0, vb1)
            if enclosing_vb is None:
                continue
            if _in_any_block(m.start(), container_blocks):
                add_hit("mask-in-animated-view", m.start())
                continue
            vb0, vb1 = enclosing_vb
            if RX_ANIMATED_VIEW_SIGNAL.search(clean[vb0:vb1]):
                add_hit("mask-in-animated-view", m.start())
                continue
            enc_type = _enclosing_type(type_blocks, m.start())
            if enc_type is not None and RX_ANIMATED_VIEW_SIGNAL.search(clean[enc_type[3] : enc_type[4]]):
                add_hit("mask-in-animated-view", m.start())

    # glass-effect-animated-size
    if RX_GLASS_EFFECT.search(clean):
        # Cache gesture/animation-mutated @State/@Binding var names per type block
        mutated_state_cache: dict[tuple[int, int], set[str]] = {}

        def _mutated_state_vars(tb: tuple[str, int, int, int, int] | None) -> set[str]:
            if tb is None:
                return set()
            key = (tb[3], tb[4])
            if key in mutated_state_cache:
                return mutated_state_cache[key]
            t_src = clean[tb[3] : tb[4]]
            found: set[str] = set()
            if RX_GESTURE_OR_ANIM_CONTEXT.search(t_src):
                for vm in RX_STATE_OR_BINDING_VAR.finditer(t_src):
                    vname = vm.group(1)
                    if re.search(rf"\b{re.escape(vname)}\s*=(?!=)", t_src):
                        found.add(vname)
            mutated_state_cache[key] = found
            return found

        for m in RX_GLASS_EFFECT.finditer(clean):
            if _in_any_block(m.start(), container_blocks) or _in_any_block(m.start(), animatable_blocks):
                add_hit("glass-effect-animated-size", m.start())
                continue
            # Check modifier chain around `.glassEffect(` within the innermost enclosing brace block
            chain_lo, chain_hi = enclosing_scope(some_view_blocks, pairs, m.start(), clean)
            ln = offset_to_line(line_starts, m.start())
            win_lo = max(chain_lo + 1, line_starts[max(0, ln - 1 - 10)])
            win_hi_line = min(len(line_starts) - 1, ln - 1 + 5)
            win_hi = min(chain_hi, line_starts[win_hi_line] if win_hi_line > ln - 1 else chain_hi)
            if win_hi < m.end():
                win_hi = chain_hi
            flat_chain = _strip_nested_braces(clean[win_lo:win_hi])
            enc_type = _enclosing_type(type_blocks, m.start())
            mut_vars = _mutated_state_vars(enc_type)
            flagged = False
            for fm in RX_FRAME_MODIFIER.finditer(flat_chain):
                paren_open = fm.end() - 1
                paren_close = find_matching_paren(flat_chain, paren_open)
                if paren_close == -1:
                    continue
                args = flat_chain[paren_open + 1 : paren_close]
                if RX_FRAME_DYNAMIC_TOKEN.search(args):
                    flagged = True
                    break
                if mut_vars and any(
                    re.search(rf"\b{re.escape(v)}\b(?!\s*:)", args) for v in mut_vars
                ):
                    flagged = True
                    break
            if flagged:
                add_hit("glass-effect-animated-size", m.start())

    # animatable-layout-thrash
    if animatable_blocks and body_blocks:
        for b0, b1 in body_blocks:
            enc_type = _enclosing_type(type_blocks, b0)
            if enc_type is None or enc_type[0] not in animatable_type_names:
                continue
            for m in RX_ANIMATABLE_THRASH.finditer(clean, b0 + 1, b1):
                add_hit("animatable-layout-thrash", m.start())

    scan_threading(rel, clean, pairs, line_starts, add_hit, seen)

    # decode-in-progress-callback
    if RX_PROGRESS_FUNC.search(clean) or RX_PROGRESS_CLOSURE.search(clean):
        scan_progress_decode(clean, pairs, add_hit)

    hits.sort(key=lambda h: (h.line, RULE_ORDER[h.rule]))
    return hits


def scan_threading(
    rel: str,
    clean: str,
    pairs: dict[int, int],
    line_starts: list[int],
    add_hit,
    seen: set[tuple[str, int]],
) -> None:
    LOCAL_MAIN_TYPES.clear()
    if "extension" in clean:
        LOCAL_MAIN_TYPES.update(collect_main_types("", clean))
    iso = Isolation(clean, pairs)

    def line_of(off: int) -> int:
        return offset_to_line(line_starts, off)

    def not_awaited(off: int) -> bool:
        return not _preceded_by(clean, off, "await") and not _preceded_by(clean, off, "try await")

    # mainactor-low-priority-task: the explicit form only (`{ @MainActor in`). A plain `Task(priority:)` that
    # inherits main and only awaits off-main work passes its priority on to that work, which is what priority is for.
    for m in (RX_LOW_PRIORITY_MAIN_TASK.finditer(clean) if "priority" in clean else ()):
        add_hit("mainactor-low-priority-task", m.start())

    for match in re.finditer(r"\bTask\s*\.\s*detached\s*(?:\([^{}]*?\)\s*)?\{", clean):
        opening = match.end() - 1
        closing = pairs.get(opening)
        if closing is not None and re.match(r"\s*\.\s*value\b", clean[closing + 1:]):
            add_hit("inline-detached-task-value", match.start())

    # formatter-or-regex-not-cached (formatter-in-body keeps the literal render-block hits)
    l5 = []
    if "Formatter" in clean or "NSRegularExpression" in clean or "NSDataDetector" in clean:
        l5.append(RX_FORMATTER_ANY)
    if "Regex" in clean or re.search(r"[(:=,]\s*#?/[^/*\s]", clean):
        l5.append(RX_REGEX_BUILD)
    for rx in l5:
        for m in rx.finditer(clean):
            ln = line_of(m.start())
            if ("formatter-in-body", ln) in seen:
                continue
            if iso.is_cached(m.start()):
                continue
            add_hit("formatter-or-regex-not-cached", m.start())

    # json-in-mainactor (sync-io-in-render keeps the literal render-block hits)
    has_coding = "JSON" in clean or "PropertyList" in clean
    coder_names = {m.group(1) for m in RX_CODER_BINDING.finditer(clean)} if has_coding else set()
    json_sites = [(m.start(), m.end()) for m in RX_INLINE_CODER.finditer(clean)] if has_coding else []
    json_sites += [(m.start(), m.end()) for m in RX_SERIALIZATION.finditer(clean)] if has_coding else []
    if coder_names:
        rx_named = re.compile(rf"(?<![\w])(?:{'|'.join(map(re.escape, sorted(coder_names)))})\s*\.\s*(?:decode|encode)\s*\(")
        json_sites += [(m.start(), m.end()) for m in rx_named.finditer(clean)]
    for off, argument in sorted(set(json_sites)):
        if not iso.is_main(off):
            continue
        if ("sync-io-in-render", line_of(off)) not in seen:
            add_hit("json-in-mainactor", off)

    for off in sorted(blocking_work_sites(clean)):
        if ("sync-io-in-render", line_of(off)) not in seen and not_awaited(off) and iso.is_main(off):
            add_hit("blocking-work-on-main", off)

    scan_render_pipeline(rel, clean, pairs, line_starts, add_hit, seen, iso)

    # motion-clock-on-main
    if ("CADisplayLink" in clean or "TimelineView" in clean or "Timer" in clean
                                              or "environment" in clean):
        for rx in (RX_DISPLAYLINK_CTOR, RX_TIMELINE_ANIMATION, RX_FAST_TIMER):
            for m in rx.finditer(clean):
                add_hit("motion-clock-on-main", m.start())
        for m in RX_ENV_WRITE.finditer(clean):
            close = find_matching_paren(clean, clean.index("(", m.start()))
            if close != -1 and RX_CONTINUOUS_PROGRESS_READ.search(clean[m.end() : close]):
                add_hit("motion-clock-on-main", m.start())


def scan_render_pipeline(
    rel: str,
    clean: str,
    pairs: dict[int, int],
    line_starts: list[int],
    add_hit,
    seen: set[tuple[str, int]],
    iso: Isolation,
) -> None:
    """Render-pipeline rules: measure and rasterize off main, few views per row, value rows, gated and
    diffed list applies, cells that only assign, transitions committed to Core Animation, views that never set
    their own frame."""
    LOCAL_CLASS_SUPER.clear()
    LOCAL_CLASS_SUPER.update(collect_class_supers(clean))
    LOCAL_RASTER_HELPERS.clear()
    if not RASTER_HELPERS:  # a file scanned alone (selftest); scan_codebase collects the whole tree's up front
        LOCAL_RASTER_HELPERS.update(collect_raster_helpers(clean, pairs))
    raster_helpers = RASTER_HELPERS | LOCAL_RASTER_HELPERS

    def line_of(off: int) -> int:
        return offset_to_line(line_starts, off)

    # Funcs of this file by name, for same-file call following (built on first use).
    funcs: dict[str, list[tuple[int, int]]] = {}

    def func_table() -> dict[str, list[tuple[int, int]]]:
        if not funcs:
            funcs["\0"] = []
            for m in re.finditer(r"\bfunc\s+(\w+)", clean):
                b = _find_header_brace(clean, m.end(), max_gap=600)
                if b != -1 and b in pairs:
                    funcs.setdefault(m.group(1), []).append((b, pairs[b]))
        return funcs
    rx_call = re.compile(r"(?<![.\w])(?:(?:self|Self)\s*\.\s*)?(\w+)\s*\(|(?<![\w])(?:self|Self)\s*\.\s*(\w+)\s*\(")

    def follow(b0: int, b1: int, find, depth: int, chain: tuple[str, ...],
               skip: list[tuple[int, int]] = (), stop=None) -> list[tuple[int, tuple[str, ...]]]:
        """Hits of `find(lo, hi)` inside (b0, b1), plus inside same-file funcs it calls (bare or self./Self.),
        up to `depth` levels. Offsets inside `skip` blocks (a body's event callbacks) are left out."""
        out = [(off, chain) for off in find(b0, b1) if not _in_any_block(off, skip)]
        if depth <= 0:
            return out
        table = func_table()
        for cm in rx_call.finditer(clean, b0 + 1, b1):
            if skip and _in_any_block(cm.start(), skip):
                continue
            name = cm.group(1) or cm.group(2)
            if name not in table or name in chain or _preceded_by(clean, cm.start(), "func"):
                continue
            for f0, f1 in table[name]:
                if f0 <= b0 <= f1:
                    continue  # recursion into the scope itself
                if stop is not None and stop(f0, f1):
                    continue
                out += follow(f0, f1, find, depth - 1, chain + (name,), (), stop)
        return out

    def emit(rule: str, off: int, chain: tuple[str, ...] = ()) -> None:
        add_hit(rule, off, " → ".join(chain))

    def innermost_decl(off: int) -> tuple[int, int] | None:
        for b in iso.enclosing(off):
            if iso.kind(b)[0] in ("decl", "computed"):
                return b, pairs[b]
        return None

    def decl_text(off: int) -> str:
        """The enclosing func's header and body (or the enclosing statement block when none)."""
        d = innermost_decl(off)
        if d is None:
            enc = iso.enclosing(off)
            if not enc:
                return clean
            return clean[enc[0] : pairs[enc[0]]]
        return _header_tail(clean, d[0]) + clean[d[0] : d[1]]

    def type_name_at(off: int) -> str:
        t = iso.type_of(off)
        if t is None:
            return ""
        m = None
        for m2 in RX_TYPE_KW.finditer(_header_tail(clean, t[0])):
            if m2.group(2) not in NOT_TYPE_NAMES:
                m = m2
        return m.group(2) if m else ""

    def family_at(off: int) -> str:
        name = type_name_at(off)
        return class_family(name) if name else ""

    def body_callbacks(b0: int, b1: int) -> list[tuple[int, int]]:
        """Closures inside a body that run on events, not while rendering: the known callback modifiers, any
        closure that takes parameters (`{ photos in`) unless a ForEach/GeometryReader/Canvas owns it, and closures
        passed to a non-content label (`onOpen: {`)."""
        out = find_callback_closures(clean, pairs, b0, b1)
        for c0 in (b for b in iso.opens if b0 < b < b1):
            head = clean[max(b0, c0 - 160) : c0]
            if RX_PARAM_CLOSURE.match(clean, c0) and not RX_RENDER_CLOSURE_OWNER.search(head):
                out.append((c0, pairs[c0]))
                continue
            lm = re.search(r"\b(\w+)\s*:\s*$", head)
            if lm and lm.group(1) not in RENDER_LABELS:
                out.append((c0, pairs[c0]))
        return out

    layout_blocks = find_decl_blocks(clean, pairs, RX_LAYOUT_FUNCS) if "func " in clean else []
    view_layout_blocks = find_decl_blocks(clean, pairs, RX_VIEW_LAYOUT_FUNCS) if "ayout" in clean else []
    body_blocks = find_decl_blocks(clean, pairs, RX_SWIFTUI_BODY) if "body" in clean else []
    # Does the file declare or extend a UIView / CALayer / UIViewController subclass at all?
    uikit_file = any(class_family(n) for n in LOCAL_CLASS_SUPER) or any(
        class_family(name) for name in set(re.findall(r"\bextension\s+([\w.]+)", clean))
    )

    # ---- text-measure-on-main ------------------------------------------------------------------------------
    has_measure = any(t in clean for t in ("boundingRect", "CTFramesetter", "CTTypesetter", "CTLineCreate", "withAttributes",
                                           "ensureLayout", "systemLayoutSizeFitting", "size()", "sizeThatFits"))

    def text_measure_sites(lo: int, hi: int) -> list[int]:
        if not has_measure:
            return []
        out = [m.start() for m in RX_TEXT_MEASURE.finditer(clean, lo, hi)]
        for m in (RX_ATTR_SIZE.finditer(clean, lo, hi) if "size()" in clean or "AttributedString" in clean else ()):
            if not m.group(0).startswith("."):
                close = find_matching_paren(clean, clean.index("(", m.start()))
                if close != -1 and re.match(r"\s*\.\s*size\s*\(\s*\)", clean[close + 1 : close + 20]):
                    out.append(m.start())
                continue
            ident = _ident_before(clean, m.start())
            if ident is None or ident in ("self", "Self", "bounds", "frame", "image", "view", "layer"):
                continue
            text = decl_text(m.start())
            if re.search(rf"(?i)attributed", ident) or re.search(
                rf"\b{re.escape(ident)}\s*(?::\s*NS(?:Mutable)?AttributedString\b|=\s*NS(?:Mutable)?AttributedString\s*\()",
                text,
            ):
                out.append(m.start())
        for m in (RX_LABEL_SIZE_FITS.finditer(clean, lo, hi) if "sizeThatFits" in clean else ()):
            recv = _ident_before(clean, m.start())
            if recv is None:
                continue
            typed = re.search(
                rf"\b{re.escape(recv)}\s*(?::\s*UI(?:Label|TextView|TextField)\b|=\s*UI(?:Label|TextView|TextField)\s*\()",
                clean,
            )
            hosted = False
            if recv in ("label", "text", "textView", "uiView"):
                d = innermost_decl(m.start())
                hosted = d is not None and RX_HOSTED_SIZE_FITS.search(_header_tail(clean, d[0])) is not None
            if typed or hosted:
                out.append(m.start())
        return out

    if has_measure:
        for off in sorted(set(text_measure_sites(0, len(clean)))):
            if not iso.is_main(off):
                continue
            if RX_WIDTH_CACHE.search(decl_text(off)):
                continue
            emit("text-measure-on-main", off)

    # ---- cell-self-sizing -----------------------------------------------------------------------------------
    if "UICollectionView" in clean:
        overrides = [m for m in RX_PREFERRED_ATTRS.finditer(clean)]
        model_heights = False
        for m in overrides:
            b = _find_header_brace(clean, m.end(), max_gap=400)
            if b != -1 and b in pairs and not re.search(r"\bsuper\s*\.\s*preferredLayoutAttributesFitting\b", clean[b : pairs[b]]):
                model_heights = True
        if not model_heights:
            for m in RX_SELF_SIZING.finditer(clean):
                add_hit("cell-self-sizing", m.start())
            for m in RX_LAYOUT_SIZE_OPEN.finditer(clean):
                close = find_matching_paren(clean, m.end() - 1)
                if close == -1:
                    continue
                for em in RX_ESTIMATED.finditer(clean, m.end(), close):
                    add_hit("cell-self-sizing", em.start())

    # ---- image-decode-on-main -------------------------------------------------------------------------------
    for m in RX_IMAGE_DECODE.finditer(clean):
        if not iso.is_main(m.start()):
            continue
        if RX_DECODE_PREPARED.search(decl_text(m.start())):
            continue
        emit("image-decode-on-main", m.start())

    for match in RX_DRAW_HIERARCHY.finditer(clean):
        emit("draw-hierarchy-on-main", match.start())
    for match in RX_SNAPSHOT_VIEW.finditer(clean):
        close = find_matching_paren(clean, match.end() - 1)
        if close > 0 and RX_SNAPSHOT_UPDATES.search(clean, match.end(), close):
            emit("draw-hierarchy-on-main", match.start())

    # ---- raster-in-layout -----------------------------------------------------------------------------------
    rx_helper_call = None
    if raster_helpers:
        rx_helper_call = re.compile(
            r"\b(?:" + "|".join(re.escape(h).replace(r"\.", r"\s*\.\s*") for h in sorted(raster_helpers)) + r")\s*\("
        )

    may_raster = has_raster_token(clean) or (rx_helper_call is not None and rx_helper_call.search(clean) is not None)

    def raster_sites(lo: int, hi: int) -> list[int]:
        if not may_raster:
            return []
        out = [m.start() for m in RX_RASTER.finditer(clean, lo, hi)]
        if RX_OUTPUT_IMAGE.search(clean, lo, hi):
            out += [m.start() for m in RX_CIFILTER.finditer(clean, lo, hi)]
        if rx_helper_call is not None:
            for m in rx_helper_call.finditer(clean, lo, hi):
                if RX_FIXTURE.search(m.group(0)) or re.search(r"\bawait\s+(?:try[?!]?\s+)?$", clean[max(0, m.start() - 16) : m.start()]):
                    continue  # a fixture, or an async helper that renders off main
                out.append(m.start())
        return out

    raster_scopes = list(layout_blocks) + list(body_blocks)
    task_scopes: set[tuple[int, int]] = set()
    for m in (RX_TASK_MODIFIER.finditer(clean) if ".task" in clean else ()):
        b = m.end() - 1
        if b in pairs and iso.is_main(b) and not RX_IDLE_GATE.search(clean, b, pairs[b]):
            raster_scopes.append((b, pairs[b]))
            task_scopes.add((b, pairs[b]))

    def gated(f0: int, f1: int) -> bool:  # a func that waits for the page to be still or idle before drawing
        return RX_IDLE_GATE.search(clean, f0, f1) is not None
    raster_done: set[int] = set()
    body_set = set(body_blocks)
    for b0, b1 in (raster_scopes if may_raster else ()):
        scope_name = re.search(r"\bfunc\s+(\w+)|\bvar\s+(body)\b|\.\s*(task)\b", _header_tail(clean, b0) + clean[max(0, b0 - 40) : b0])
        label = next((g for g in scope_name.groups() if g), "scope") if scope_name else "scope"
        stop = gated if (b0, b1) in task_scopes else None
        found = follow(b0, b1, raster_sites, 2, (label,), (), stop)
        if found and (b0, b1) in body_set:  # a body's event callbacks (onChange, Button actions, …) don't render
            found = follow(b0, b1, raster_sites, 2, (label,), body_callbacks(b0, b1))
        for off, chain in found:
            if ("graphics-context-in-render", line_of(off)) in seen:
                continue
            d = innermost_decl(off)
            key = d[0] if d is not None else off  # one hit per func that rasterizes
            if key in raster_done:
                continue
            raster_done.add(key)
            emit("raster-in-layout", off, chain)
    for m in RX_DRAW_RECT_OVERRIDE.finditer(clean):
        if family_at(m.start()) == "view":
            emit("raster-in-layout", m.start())

    # ---- view-per-item --------------------------------------------------------------------------------------
    if uikit_file:
        loops: list[tuple[int, int]] = []
        static_arrays = {sm.group(1) for sm in re.finditer(r"\bstatic\s+let\s+(\w+)\s*(?::\s*\[[^\]]*\]\s*)?=\s*\[", clean)}
        for m in RX_LOOP_OPEN.finditer(clean):
            b = m.end() - 1
            if b not in pairs:
                continue
            seq = (m.group(1) or "").strip()
            if seq:
                if seq.startswith("["):
                    continue
                rng = re.match(r"^\(?\s*0\s*(\.\.<|\.\.\.)\s*(\d+)\s*\)?", seq)
                if rng and int(rng.group(2)) <= (4 if rng.group(1) == "..<" else 3):
                    continue
                head = re.sub(r"^(?:Self|self|[A-Z]\w*)\s*\.\s*", "", seq).split(".")[0].split("(")[0].strip()
                if head in static_arrays:
                    continue
            elif m.group(0).lstrip(".").lstrip().startswith(("forEach", "map", "compactMap", "flatMap")):
                recv = re.search(r"([\w.\]\)]+)\s*$", clean[max(0, m.start() - 80) : m.start()])
                r = recv.group(1) if recv else ""
                if r.endswith("]") or re.sub(r"^(?:Self|self|[A-Z]\w*)\.", "", r).split(".")[0] in static_arrays:
                    continue
            loops.append((b, pairs[b]))
        loops = [blk for blk in loops if family_at(blk[0]) in ("view", "controller")]
        for l0, l1 in loops:
            for m in RX_UIKIT_CTOR.finditer(clean, l0, l1):
                name = m.group(1)
                if not (re.match(r"^UI\w*View$|^UILabel$|^UIButton$|^UIControl$|^UITextField$|^UISwitch$|^UISlider$", name)
                        or class_family(name) == "view"):
                    continue
                if re.search(r"(?::|->|\bas[?!]?|\bis)\s*$", clean[max(0, m.start() - 8) : m.start()]):
                    continue
                if family_at(m.start()) not in ("view", "controller"):
                    continue
                emit("view-per-item", m.start())

    # ---- list-reload-not-diffed -----------------------------------------------------------------------------
    for m in (RX_RELOAD_DATA.finditer(clean) if "reloadData" in clean else ()):
        recv = _ident_before(clean, m.start())
        if recv is None:
            continue
        if re.search(r"(?i)collection|table", recv) or re.search(
            rf"\b{re.escape(recv)}\s*(?::\s*UI(?:Collection|Table)View\b|=\s*UI(?:Collection|Table)View\s*\()", clean
        ):
            add_hit("list-reload-not-diffed", m.start())
    for m in RX_RELOAD_DIFFABLE.finditer(clean):
        add_hit("list-reload-not-diffed", m.start())
    if ".id" in clean:
        close_to_open = None
        for m in RX_ID_MODIFIER.finditer(clean):
            close = find_matching_paren(clean, m.end() - 1)
            if close == -1 or not RX_RELOAD_TOKEN.match(clean[m.end() : close]):
                continue
            if close_to_open is None:
                close_to_open = _paren_pairs(clean)
            if RX_LIST_ROOT.match(_chain_root(clean, m.start(), close_to_open)):
                add_hit("list-reload-not-diffed", m.start())

    # ---- cell-config-does-work ------------------------------------------------------------------------------
    cell_scopes: list[tuple[int, int, str]] = []
    cellish = "Cell" in clean or "UIHostingConfiguration" in clean
    for m in (RX_CELL_REGISTRATION.finditer(clean) if cellish and "Registration" in clean else ()):
        blk = _closure_after(clean, pairs, m.end())
        if blk:
            cell_scopes.append((blk[0], blk[1], "registration"))
    for m in (RX_CELL_FUNCS.finditer(clean) if cellish else ()):
        b = _find_header_brace(clean, m.start() + 4, max_gap=600)
        if b != -1 and b in pairs:
            cell_scopes.append((b, pairs[b], re.search(r"cellForItemAt|willDisplay|cellForRowAt", m.group(0)).group(0)))
    for m in (RX_CELL_CONFIGURE.finditer(clean) if cellish and uikit_file else ()):
        name = type_name_at(m.start())
        if name and any(re.match(r"^UI\w*(?:Collection|Table)\w*Cell$", n) for n in _class_chain(name)):
            b = _find_header_brace(clean, m.end(), max_gap=600)
            if b != -1 and b in pairs:
                cell_scopes.append((b, pairs[b], "configure"))
    for m in (RX_HOSTING_CONFIG.finditer(clean) if "UIHostingConfiguration" in clean else ()):
        b = m.end() - 1
        if b in pairs:
            cell_scopes.append((b, pairs[b], "UIHostingConfiguration"))
    if cell_scopes:
        typed_stores = {m.group(1) for m in RX_STORE_TYPED_BINDING.finditer(clean)}
        rx_typed_store = (
            re.compile(rf"(?<![.\w])(?:self\s*\.\s*)?(?:{'|'.join(map(re.escape, sorted(typed_stores)))})\s*[?!]?\s*\.\s*\w+\s*\(")
            if typed_stores else None
        )

        def cell_work(lo: int, hi: int) -> list[int]:
            out = [m.start() for m in RX_CELL_WORK.finditer(clean, lo, hi)]
            for rx in (RX_STORE_STATIC_CALL, RX_STORE_BY_NAME, RX_SQLITE_CALL, RX_IMAGE_DECODE, RX_TEXT_MEASURE, RX_RASTER):
                out += [m.start() for m in rx.finditer(clean, lo, hi)]
            if rx_typed_store is not None:
                out += [m.start() for m in rx_typed_store.finditer(clean, lo, hi)]
            return out

        for b0, b1, label in cell_scopes:
            for off, chain in follow(b0, b1, cell_work, 1, (label,)):
                emit("cell-config-does-work", off, chain)

    # ---- uikit-animate-swiftui-animation --------------------------------------------------------------------
    for m in (RX_UIVIEW_ANIMATE.finditer(clean) if "animate" in clean else ()):
        close = find_matching_paren(clean, m.end() - 1)
        if close == -1:
            continue
        args = clean[m.end() : close]
        if re.search(r"(?<![\w])changes\s*:", args) or RX_SWIFTUI_ANIMATION_ARG.match(args):
            add_hit("uikit-animate-swiftui-animation", m.start())
    if "context" in clean and re.search(r"\bUIView(?:Controller)?Representable\b", clean):
        for m in RX_CONTEXT_ANIMATE.finditer(clean):
            add_hit("uikit-animate-swiftui-animation", m.start())

    # ---- text-bounds-animated -------------------------------------------------------------------------------
    want_types = "Animatable" in clean or ".font" in clean and ("animation" in clean or "withAnimation" in clean)
    type_blocks = find_type_blocks(clean, pairs) if want_types else []
    if "Animatable" in clean:
        anim_types = {
            name for name, d0, h1, t0, t1 in type_blocks
            if RX_ANIMATABLE_CONFORMANCE.search(clean[d0:h1]) or RX_ANIMATABLE_DATA.search(clean[t0:t1])
        }
        for b0, b1 in body_blocks:
            owner = _enclosing_type(type_blocks, b0)
            if owner is None or owner[0] not in anim_types:
                continue
            for m in RX_FONT_LIKE.finditer(clean, b0 + 1, b1):
                add_hit("text-bounds-animated", m.start())
    if ".font" in clean and ("animation" in clean or "withAnimation" in clean):
        for name, d0, h1, t0, t1 in type_blocks:
            animated: set[str] = set()
            for m in RX_ANIMATION_VALUE.finditer(clean, t0, t1):
                animated.add(re.sub(r"^self\.", "", m.group(1)))
            for m in RX_WITH_ANIMATION.finditer(clean, t0, t1):
                b = m.end() - 1
                if b in pairs:
                    for am in RX_ASSIGNED_PATH.finditer(clean, b + 1, pairs[b]):
                        animated.add(re.sub(r"^self\.", "", re.sub(r"\s+", "", am.group(1))))
            animated.discard("")
            if not animated:
                continue
            rx_anim = re.compile(r"(?<![.\w])(?:self\s*\.\s*)?(?:" + "|".join(
                re.escape(a).replace(r"\.", r"\s*\.\s*") for a in sorted(animated)) + r")\b(?!\s*:)")
            for m in RX_FONT_CALL.finditer(clean, t0, t1):
                if _enclosing_type(type_blocks, m.start()) != (name, d0, h1, t0, t1):
                    continue
                close = find_matching_paren(clean, m.end() - 1)
                if close != -1 and rx_anim.search(clean, m.end(), close):
                    add_hit("text-bounds-animated", m.start())
    if "UIView" in clean or "addAnimations" in clean or "transition." in clean:
        for m in RX_UIKIT_ANIMATION_CALL.finditer(clean):
            blocks: list[tuple[int, int]] = []
            if m.group(0).rstrip().endswith("{"):
                b = m.end() - 1
                if b in pairs:
                    blocks.append((b, pairs[b]))
            else:
                close = find_matching_paren(clean, m.end() - 1)
                if close == -1:
                    continue
                am = re.search(r"\banimations\s*:\s*\{", clean[m.end() : close])
                if am:
                    b = m.end() + am.end() - 1
                    if b in pairs:
                        blocks.append((b, pairs[b]))
                else:
                    j = close + 1
                    while j < len(clean) and clean[j] in " \t\r\n":
                        j += 1
                    if j < len(clean) and clean[j] == "{" and j in pairs:
                        blocks.append((j, pairs[j]))
            for b0, b1 in blocks:
                for wm in RX_TEXT_BOX_WRITE.finditer(clean, b0 + 1, b1):
                    recv = wm.group(1)
                    if recv is None:
                        add_hit("text-bounds-animated", wm.start())
                        continue
                    head = re.sub(r"^self\s*\.\s*", "", recv)
                    if head == "self":
                        continue
                    if RX_TEXTISH_NAME.match(head) or re.search(
                        rf"\b{re.escape(head)}\s*(?::\s*{TEXT_VIEW_TYPES}\b|=\s*{TEXT_VIEW_TYPES}\s*\()", clean
                    ):
                        add_hit("text-bounds-animated", wm.start())

    # ---- layout-invalidates-self ----------------------------------------------------------------------------
    feedback_lines: set[int] = set()
    for b0, b1 in view_layout_blocks:
        for m in RX_LAYOUT_FEEDBACK.finditer(clean, b0 + 1, b1):
            feedback_lines.add(line_of(m.start()))
            add_hit("layout-invalidates-self", m.start())

    # ---- view-sets-own-frame --------------------------------------------------------------------------------
    if uikit_file:
        for m in RX_OWN_GEOMETRY.finditer(clean):
            if re.search(r"\b(?:let|var)\s+$", clean[max(0, m.start() - 8) : m.start()]):
                continue
            if line_of(m.start()) in feedback_lines:
                continue
            if family_at(m.start()) not in ("view", "layer"):
                continue
            d = innermost_decl(m.start())
            if d is None:
                continue
            head = _header_tail(clean, d[0])
            if re.search(r"\binit\s*[?!]?\s*\(", head):
                continue
            prop = m.group(1)
            if re.search(rf"(?:\b(?:let|var)\s+{prop}\b|[(,]\s*(?:\w+\s+)?{prop}\s*:)", head + clean[d[0] : m.start()]):
                continue
            # a closure parameter named like the property (`{ frame in`) shadows it too
            if any(re.match(rf"\{{\s*(?:\[[^\]]*\]\s*)?\(?\s*(?:\w+\s*,\s*)*{prop}\b[^{{}}]*?\bin\b", clean[b : b + 120])
                   for b in iso.enclosing(m.start()) if iso.kind(b)[0] == "closure"):
                continue
            add_hit("view-sets-own-frame", m.start())


def scan_text(rel: str, src: str) -> list[Hit]:
    """Every un-suppressed hit in one Swift source (the rules, then offscreen-pass)."""
    hits = _scan_text_rules(rel, src)
    extra = scan_offscreen(rel, src, {h.line for h in hits if h.rule in OFFSCREEN_OVERLAP_RULES})
    if extra:
        hits = hits + extra
        hits.sort(key=lambda h: (h.line, RULE_ORDER[h.rule]))
    return hits
