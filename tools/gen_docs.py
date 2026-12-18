#!/usr/bin/env python3
# SPDX-License-Identifier: CC0-1.0 OR 0BSD
"""Write docs/rules/<id>.md and the rule table in README.md from the rule specs and tools/examples.py.

    python3 tools/gen_docs.py          rewrite them
    python3 tools/gen_docs.py --check  exit 1 if any is stale (the tests run this too)
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from examples import EXAMPLES  # noqa: E402
from ios_perf_lint._rules import RULE_BY_ID, RULES  # noqa: E402

# The README table's order: the frame killers we see most in real apps first, then the rest by category.
TOP = [
    "main-thread-block", "image-decode-on-main", "formatter-in-body", "offscreen-pass", "cell-self-sizing",
    "sync-io-in-render", "text-measure-on-main", "json-in-mainactor", "cell-config-does-work", "list-reload-not-diffed",
    "displaylink-120hz", "scroll-hotpath-thrash", "layout-invalidates-self", "raster-in-layout",
]

CATCHES = {
    "main-thread-block": "`Thread.sleep`, `sleep()`/`usleep()`, and `DispatchSemaphore.wait()` with no timeout, anywhere in app code.",
    "timed-dispatch-wait": "`DispatchSemaphore.wait(timeout:)` and `DispatchGroup.wait(timeout:)`/`wait(wallTimeout:)` on a semaphore or group declared in the file.",
    "sync-io-in-render": "`Data(contentsOf:)`, `String(contentsOf:)`, `FileManager.contents(atPath:)`, `JSONDecoder().decode` and `sqlite3_*` calls inside a SwiftUI `body`, `layoutSubviews`, `scrollViewDidScroll` or `draw(_:)`.",
    "formatter-in-body": "`DateFormatter()`, `NumberFormatter()`, `ISO8601DateFormatter()`, `ByteCountFormatter()` and `NSRegularExpression(...)` built inside a SwiftUI `body`, `layoutSubviews`, `scrollViewDidScroll` or `draw(_:)`, unless they're declared static.",
    "formatter-or-regex-not-cached": "Formatters, `NSRegularExpression`, `NSDataDetector` and Swift `Regex` values built anywhere but a `static let`, a lazy property or a cache.",
    "json-in-mainactor": "`JSONDecoder`/`JSONEncoder`/`PropertyListDecoder`/`PropertyListEncoder` coding and `JSONSerialization` in code the main actor runs: views, `@MainActor` types and their extensions, `MainActor.run` closures.",
    "blocking-work-on-main": "`Data(contentsOf:)`, `.write(to:)`, `FileManager` file operations, `FileHandle`, `SecItem*` Keychain calls, GRDB writes and `AVSpeechSynthesizer` set-up in main-actor code.",
    "image-decode-on-main": "`UIImage(data:)`, `UIImage(contentsOfFile:)` and `CGImageSourceCreateImageAtIndex` in main-actor code that never prepares the image for display (`byPreparingForDisplay`, `preparingThumbnail`, `CGImageSourceCreateThumbnailAtIndex`).",
    "text-measure-on-main": "`boundingRect(with:)`, `size(withAttributes:)`, Core Text framesetters and lines, `ensureLayout` and `sizeThatFits` on labels and text views, in main-actor code that doesn't read the result from a cache.",
    "graphics-context-in-render": "`UIGraphicsImageRenderer`, `CGContext` and `CIContext` created inside a SwiftUI `body` or `scrollViewDidScroll`.",
    "raster-in-layout": "Image renderers, `ImageRenderer`, `CGContext`, `CIFilter` output and `drawHierarchy` reached from `layoutSubviews`, `viewDidLayoutSubviews`, `updateUIView`, a SwiftUI `body` or a `.task` that doesn't wait for the scroll to settle (following same-file calls two deep), and `draw(_:)` overrides in views.",
    "draw-hierarchy-on-main": "`drawHierarchy(in:afterScreenUpdates:)` and `snapshotView(afterScreenUpdates: true)`.",
    "decode-in-progress-callback": "A file read or a JSON/plist decode reachable from a progress callback (a func named `*Progress*`/`report*`, or a `progress:` closure), following calls four deep across files.",
    "offscreen-pass": "Every site that adds an offscreen pass: `mask`/`maskView`, `shouldRasterize = true`, `filters`/`backgroundFilters`, `allowsGroupOpacity = true`, a layer shadow with no `shadowPath` in its type, and SwiftUI `.mask`, `.shadow`, `.blur`, `.compositingGroup()`, `.drawingGroup()` and `.luminanceToAlpha()`.",
    "scrollview-blur-or-shadow": "`.blur(radius:)` and `.shadow(...)` inside a `List`, `ForEach` or lazy stack row with no `.compositingGroup()`/`.drawingGroup()` nearby.",
    "mask-in-animated-view": "SwiftUI `.mask` in a view that animates, takes a gesture, or sits inside a list or scroll view.",
    "glass-effect-animated-size": "`.glassEffect(...)` on a view whose `.frame` depends on animated or gesture-driven state, or inside a lazy container or an `Animatable` type.",
    "cell-self-sizing": "`UICollectionLayoutListConfiguration`, `.estimated(...)` dimensions, `estimatedItemSize`, `UICollectionViewFlowLayout.automaticSize` and `selfSizingInvalidation`, unless the file overrides `preferredLayoutAttributesFitting` without calling super.",
    "cell-config-does-work": "`await`, `Task {}`, decoders, `layoutIfNeeded()`, attributed-string building, SQLite and configured store calls, image decodes, text measuring and rasterizing inside a cell registration, `cellForItemAt`, `willDisplay`, a cell's `configure` method or a `UIHostingConfiguration`, one call deep.",
    "list-reload-not-diffed": "`reloadData()` on a collection or table view, `reloadItems`, `reloadSections`, `applySnapshotUsingReloadData`, and `.id(token)` on a `List`, `ForEach`, `ScrollView` or lazy stack where the token is a UUID, a date or a reload counter.",
    "view-per-item": "A `UIView`, `UILabel`, `UIButton` (or a subclass of one) constructed inside a `for`, `while`, `forEach` or `map` over data in a view or view controller. Small fixed loops (`0..<4`) and static arrays are skipped.",
    "scroll-hotpath-thrash": "`intrinsicContentSize`, `.convert(`, `sizeThatFits` and `layoutIfNeeded()` inside `scrollViewDidScroll` or `layoutSubviews`, unless guarded by a bounds or size cache check.",
    "layout-invalidates-self": "`setNeedsLayout()`, `setNeedsUpdateConstraints()`, `invalidateIntrinsicContentSize()`, a `preferredContentSize` write, or a write to its own `frame`/`bounds` inside `layoutSubviews`, `layoutSublayers(of:)` or `viewDidLayoutSubviews`.",
    "view-sets-own-frame": "A `UIView` or `CALayer` subclass assigning its own `frame`, `bounds` or `center` outside `init`.",
    "scroll-position-id-type": "`ScrollPosition(idType:)`.",
    "displaylink-120hz": "`CADisplayLink(...)` with no `preferredFrameRateRange =` within the next six lines.",
    "motion-clock-on-main": "`CADisplayLink`, `TimelineView(.animation)`, `Timer`s that fire at 30 Hz or faster, and per-frame values written into the SwiftUI environment, outside the paths you allow.",
    "uikit-animate-swiftui-animation": "`UIView.animate(_:changes:)` with a SwiftUI `Animation` (`.spring`, `.smooth`, …) and `context.animate` in a `UIViewRepresentable`.",
    "animatable-layout-thrash": "`.frame`, `.padding`, `.mask`, `.blur` and `.glassEffect` in the `body` of a type that conforms to `Animatable` or declares `animatableData`.",
    "text-bounds-animated": "A `.font`, `.lineLimit` or `.minimumScaleFactor` in an `Animatable` body; a `.font` that reads animated state; a font, frame or text-container size written inside a UIKit animation block on a label or text view.",
    "unbounded-opqueue": "`OperationQueue()` with no `maxConcurrentOperationCount` set in the same scope.",
    "mainactor-low-priority-task": "`Task(priority: .background/.utility/.low/.medium) { @MainActor in … }` and the same on `Task.detached`.",
    "inline-detached-task-value": "`Task.detached { … }.value` awaited inline.",
}

# One line per rule for the README table; lab numbers where we have them.
SHORT = {
    "main-thread-block": "Main sleeps or waits: every frame until it wakes is lost, and a long wait is a watchdog kill.",
    "image-decode-on-main": "Images decode at full size on first draw, on main: a 12 MP photo is ~48 MB of pixels in one frame.",
    "formatter-in-body": "Formatters and regexes are costly to build (locale, ICU); in a body or layout pass that's every frame.",
    "offscreen-pass": "Masks, pathless shadows, filters and group opacity render offscreen; we measured 81% GPU time at 27-52 passes a frame.",
    "cell-self-sizing": "Each cell runs Auto Layout as it scrolls in, and the size correction moves content under the finger.",
    "sync-io-in-render": "Disk, decode and SQLite time inside body/layout/scroll callbacks comes out of the 8.33 ms frame.",
    "text-measure-on-main": "Measuring text runs a full text layout; rows measured as they appear pay it in the scroll frame.",
    "json-in-mainactor": "Decode time grows with the payload, and on main it grows into hitches.",
    "cell-config-does-work": "Cell configuration runs in the scroll frame for every cell that appears; any work there is per cell.",
    "list-reload-not-diffed": "A whole-list reload rebuilds every visible cell and drops scroll position and animations.",
    "displaylink-120hz": "Without a preferred frame rate range a display link runs at 60 Hz on a 120 Hz screen.",
    "scroll-hotpath-thrash": "Layout queries in scroll and layout callbacks force layout work on every frame of a scroll.",
    "layout-invalidates-self": "Invalidating layout from inside layout queues more passes, several per frame or without end.",
    "raster-in-layout": "Drawing bitmaps on main costs CPU per pixel, again on every layout pass that triggers it.",
    "timed-dispatch-wait": "A timed wait still blocks: 100 ms on main is 12 dropped frames at 120 Hz.",
    "formatter-or-regex-not-cached": "The same set-up cost as formatter-in-body, paid per call: often per row.",
    "blocking-work-on-main": "File, database and Keychain calls can block for tens of milliseconds under I/O pressure.",
    "graphics-context-in-render": "Each new graphics or Core Image context allocates buffers (and a GPU pipeline) in the frame.",
    "draw-hierarchy-on-main": "Drawing a view hierarchy forces a synchronous commit and render: 20 ms or more for a screen.",
    "decode-in-progress-callback": "A decode on the progress path runs at the tick rate; in our app it froze the UI during downloads.",
    "scrollview-blur-or-shadow": "A SwiftUI blur or shadow per row is an offscreen pass per visible row, per frame.",
    "mask-in-animated-view": "A mask is an offscreen pass, redone every frame while the view moves.",
    "glass-effect-animated-size": "Liquid Glass rebuilds its shape on every size change, so an animated frame rebuilds it per frame.",
    "view-per-item": "A view per word or mark is a layer, a layout node and an accessibility element each.",
    "view-sets-own-frame": "A view that places itself fights its parent's layout: extra passes or a one-frame jump.",
    "scroll-position-id-type": "ScrollPosition(idType:) feeds the visible item back into layout; we saw it loop until the app hung.",
    "motion-clock-on-main": "Per-frame clocks run app code on main every frame; Core Animation would keep going through a hitch.",
    "uikit-animate-swiftui-animation": "UIView.animate with a SwiftUI Animation ticks in the app process instead of the render server.",
    "animatable-layout-thrash": "animatableData re-runs body every frame; driving layout with it relays out the subtree per frame.",
    "text-bounds-animated": "Animating a font or a text frame re-lays-out and re-renders the text every frame.",
    "unbounded-opqueue": "An unbounded queue spawns a thread per job, all competing with the render thread.",
    "mainactor-low-priority-task": "A low-priority main-actor task still runs on main, just later: often during the next gesture.",
    "inline-detached-task-value": "An inline detached task can't be cancelled, so work for a screen that left keeps competing.",
}

TABLE_START = "<!-- rules:start (generated by tools/gen_docs.py) -->"
TABLE_END = "<!-- rules:end -->"


def page(rule_id: str) -> str:
    r = RULE_BY_ID[rule_id]
    bad, good = EXAMPLES[rule_id]
    state = "on by default" if r.default else "off by default (turn it on with `enable` in the config)"
    return f"""# `{r.id}`

{r.title}. Category: {r.category}; {state}.

## What it flags

{CATCHES[r.id]}

## Why it costs frames

{r.why}

## Bad

```swift
{bad.strip()}
```

## Good

```swift
{good.strip()}
```

## Fix

{r.fix}

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow {r.id} <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
"""


def table() -> str:
    order = TOP + [r.id for r in RULES if r.id not in TOP]
    rows = ["| Rule | Category | Why it drops frames |", "|---|---|---|"]
    for rid in order:
        r = RULE_BY_ID[rid]
        why = SHORT[rid]
        off = " (off by default)" if not r.default else ""
        rows.append(f"| [`{rid}`](docs/rules/{rid}.md){off} | {r.category} | {why} |")
    return "\n".join(rows)


def render() -> dict[str, str]:
    out = {f"docs/rules/{r.id}.md": page(r.id) for r in RULES}
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    a = readme.index(TABLE_START) + len(TABLE_START)
    b = readme.index(TABLE_END)
    out["README.md"] = readme[:a] + "\n" + table() + "\n" + readme[b:]
    return out


def main() -> int:
    check = "--check" in sys.argv[1:]
    stale = []
    for rel, text in render().items():
        path = ROOT / rel
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            continue
        stale.append(rel)
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    if check and stale:
        print("stale: " + ", ".join(stale) + " (run python3 tools/gen_docs.py)", file=sys.stderr)
        return 1
    if not check:
        print(f"wrote {len(stale)} file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
