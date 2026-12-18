# SPDX-License-Identifier: CC0-1.0 OR 0BSD
"""The rules: id, one-line title, why it costs frames, and the fix. Docs: docs/rules/<id>.md."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RuleSpec:
    id: str
    category: str
    title: str
    why: str
    fix: str
    default: bool = True  # on unless the config turns it off; opinionated rules start off


RULES: tuple[RuleSpec, ...] = (
    # --- main thread -------------------------------------------------------------------------------------------
    RuleSpec(
        "main-thread-block", "main thread",
        "Unbounded semaphore wait or blocking sleep",
        "A thread that sleeps or waits on a semaphore without a timeout misses every frame until it wakes; on the "
        "main thread that is a freeze, and a watchdog kill if it lasts.",
        "Suspend instead (async/await, a continuation, a callback). If it must block, do it off main with a timeout.",
    ),
    RuleSpec(
        "timed-dispatch-wait", "main thread",
        "Timed dispatch wait",
        "DispatchSemaphore/DispatchGroup.wait(timeout:) still blocks the calling thread up to the deadline. A 100 ms "
        "timeout on main is 12 dropped frames at 120 Hz.",
        "Suspend instead, or document with an allow comment why this wait never runs on main.",
    ),
    RuleSpec(
        "sync-io-in-render", "main thread",
        "Synchronous disk, JSON or SQLite I/O in a render path",
        "body, layoutSubviews, scrollViewDidScroll and draw run inside the frame. Disk and decode time there comes "
        "straight out of the 8.33 ms budget, and it varies with the device's storage load.",
        "Read and decode off main once, keep the result, and hand the view the finished value.",
    ),
    RuleSpec(
        "formatter-in-body", "main thread",
        "Formatter or regex built in a render path",
        "DateFormatter, NumberFormatter and NSRegularExpression are expensive to create (locale and ICU set-up); "
        "building one per body or per layout pass repeats that work every frame.",
        "Hoist it to a static or cached instance.",
    ),
    RuleSpec(
        "formatter-or-regex-not-cached", "main thread",
        "Formatter or regex built outside a static or cached holder",
        "The same set-up cost as formatter-in-body, paid wherever the function runs: often per row or per update.",
        "Keep formatters and compiled regexes in a static let or a cache keyed by their configuration.",
    ),
    RuleSpec(
        "json-in-mainactor", "main thread",
        "JSON or property-list coding on the main actor",
        "Decoding scales with the payload, and payloads grow. A decode that takes 2 ms on today's data takes 20 ms "
        "on next year's.",
        "Decode in a nonisolated or @concurrent function, or on the actor that owns the data; main assigns the result.",
    ),
    RuleSpec(
        "blocking-work-on-main", "main thread",
        "Blocking file, database or Keychain work on the main actor",
        "File system calls, database writes and Keychain queries can block for tens of milliseconds under I/O "
        "pressure, and they hold main while they do.",
        "Move the call to a background actor or a detached task and assign the result on main.",
    ),
    RuleSpec(
        "image-decode-on-main", "main thread",
        "Full-size image decode on the main thread",
        "UIImage(data:) and CGImageSourceCreateImageAtIndex decode lazily on first draw, at full size, on main. A "
        "12 MP photo is about 48 MB of pixels to decode for one frame.",
        "Decode a thumbnail off main (CGImageSourceCreateThumbnailAtIndex, preparingThumbnail(of:), "
        "byPreparingForDisplay()) and assign the prepared image.",
    ),
    RuleSpec(
        "text-measure-on-main", "main thread",
        "Text measured on the main thread",
        "boundingRect, CTFramesetter and sizeThatFits on labels run a full text layout. A list measuring rows as "
        "they appear pays it inside the scroll frame, per row.",
        "Measure off main when the row value is built and cache heights by (id, width).",
    ),
    RuleSpec(
        "graphics-context-in-render", "main thread",
        "Graphics or Core Image context created in a body or scroll callback",
        "UIGraphicsImageRenderer, CGContext and CIContext allocate backing stores and, for Core Image, a GPU "
        "pipeline. Creating one per frame stalls both.",
        "Create the context once and reuse it, or render off main and cache the image.",
    ),
    RuleSpec(
        "raster-in-layout", "main thread",
        "CPU rasterizing in layout, a body, a hosted update or an ungated .task",
        "Drawing into a bitmap on main (renderers, ImageRenderer, CIFilter output, draw(_:) overrides) is CPU work "
        "proportional to pixels, repeated on every layout pass that triggers it.",
        "Rasterize off main, cache the CGImage, and assign it to layer.contents. Prefer layers to draw(_:).",
    ),
    RuleSpec(
        "draw-hierarchy-on-main", "main thread",
        "A view hierarchy drawn into a bitmap on main",
        "drawHierarchy and snapshotView(afterScreenUpdates: true) force a synchronous commit and render of the "
        "whole subtree: often 20 ms or more for a full screen.",
        "Use snapshotView(afterScreenUpdates: false), or reuse the layer itself in the transition.",
    ),
    RuleSpec(
        "decode-in-progress-callback", "main thread",
        "File read or decode reachable from a progress callback",
        "Progress callbacks fire many times a second. A file read or decode on that path multiplies by the tick "
        "rate; in our app it froze the UI during downloads.",
        "Hold the decoded state, publish only the changed field on each tick, and throttle ticks to a few per second.",
    ),
    # --- GPU ---------------------------------------------------------------------------------------------------
    RuleSpec(
        "offscreen-pass", "GPU",
        "A new offscreen pass (mask, shadow without a path, filter, group opacity, rasterizing)",
        "Each offscreen pass makes the GPU render a layer subtree into a separate buffer and composite it back. In "
        "our lab traces a scrolling screen spent 81% of its frame time on the GPU at 27-52 offscreen passes a frame.",
        "Give shadows a shadowPath, replace masks with a cornerRadius or a pre-masked image, fade with per-layer "
        "opacity, and drop filters from anything that moves. Allow the ones you keep, with a reason.",
    ),
    RuleSpec(
        "scrollview-blur-or-shadow", "GPU",
        ".blur or .shadow inside a lazy list row",
        "A SwiftUI blur or shadow is an offscreen pass per row, re-rendered whenever the row moves, so a scrolling "
        "list pays it for every visible row on every frame.",
        "Use a pre-rendered shadow image or a flat style. .compositingGroup() at least flattens the row into one pass.",
    ),
    RuleSpec(
        "mask-in-animated-view", "GPU",
        "SwiftUI .mask in an animated, gesture-driven or scrolling view",
        "A mask is an offscreen pass, and in a moving view it is redone every frame.",
        "Use a CAGradientLayer mask on a layer that does not change, a clipShape, or no mask during motion.",
    ),
    RuleSpec(
        "glass-effect-animated-size", "GPU",
        ".glassEffect with an animated or variable frame",
        "Liquid Glass re-tessellates its shape when its size changes. Animating the frame of a glass view rebuilds "
        "it on every frame.",
        "Keep the glass view's frame fixed and animate a transform (scale or offset) instead.",
    ),
    # --- lists and cells ---------------------------------------------------------------------------------------
    RuleSpec(
        "cell-self-sizing", "lists",
        "Self-sizing collection view cells",
        "Self-sizing runs a full Auto Layout pass per cell as it appears, and the estimated-to-real size correction "
        "moves the content under the finger.",
        "Compute row heights off main from the row value and return them from the layout (or "
        "preferredLayoutAttributesFitting without calling super).",
    ),
    RuleSpec(
        "cell-config-does-work", "lists",
        "Cell configuration does more than assign",
        "Cell registration, cellForItemAt and willDisplay run inside the scroll frame for every cell that appears. "
        "An await, a store read, a decode, a measurement or a raster there is paid per cell.",
        "Configure from a finished row value only. Prefetch or build the value off main; show a placeholder until it lands.",
    ),
    RuleSpec(
        "list-reload-not-diffed", "lists",
        "Whole-list reload where a diff applies",
        "reloadData, reloadItems, applySnapshotUsingReloadData and .id(token) on a list throw away every cell and "
        "rebuild what's visible, losing scroll position and animations.",
        "Apply a diffable snapshot keyed by content id and reconfigureItems for rows whose content changed.",
    ),
    RuleSpec(
        "view-per-item", "lists",
        "One UIView created per data item in a loop",
        "A view per word, mark or note means a layer, a layout node and an accessibility element each. Hundreds of "
        "them cost layout and commit time on every change.",
        "Draw items as text runs or CALayers in one view, and expose them as UIAccessibilityElements.",
        default=False,
    ),
    # --- layout ------------------------------------------------------------------------------------------------
    RuleSpec(
        "scroll-hotpath-thrash", "layout",
        "Uncached layout query in a scroll or layout callback",
        "intrinsicContentSize, convert, sizeThatFits and layoutIfNeeded inside scrollViewDidScroll or "
        "layoutSubviews force layout work every frame of a scroll.",
        "Cache the result by bounds or content, or guard so it runs only when the input changed.",
    ),
    RuleSpec(
        "layout-invalidates-self", "layout",
        "A layout pass invalidates its own layout",
        "setNeedsLayout, invalidateIntrinsicContentSize or a frame write inside layoutSubviews schedules another "
        "layout pass, which can loop for several passes per frame or never settle.",
        "Compute sizes up front and apply them once; never invalidate from inside the pass that consumes them.",
    ),
    RuleSpec(
        "view-sets-own-frame", "layout",
        "A UIView or CALayer writes its own geometry",
        "A view that sets its own frame, bounds or center fights its parent's layout. The two passes undo each "
        "other, and you get extra layout passes or a one-frame jump.",
        "Let the parent place it (layoutSubviews of the parent, or constraints).",
        default=False,
    ),
    RuleSpec(
        "scroll-position-id-type", "layout",
        "ScrollPosition(idType:) in SwiftUI",
        "ScrollPosition(idType:) feeds the visible item back into layout, and we've seen it loop layout on large "
        "lists until the app hung.",
        "Track position with onScrollGeometryChange or a UIKit scroll view, keyed by a stable content id.",
    ),
    # --- motion ------------------------------------------------------------------------------------------------
    RuleSpec(
        "displaylink-120hz", "motion",
        "CADisplayLink without preferredFrameRateRange",
        "On ProMotion iPhones a display link without a preferred range is capped at 60 Hz, so the motion it drives "
        "runs at half the screen's rate.",
        "Set link.preferredFrameRateRange = CAFrameRateRange(minimum: 80, maximum: 120, preferred: 120) (and the "
        "CADisableMinimumFrameDurationOnPhone Info.plist key), or move the motion to Core Animation.",
    ),
    RuleSpec(
        "motion-clock-on-main", "motion",
        "Per-frame clock on the main thread",
        "CADisplayLink, TimelineView(.animation) and fast Timers run app code every frame on main. Any hitch on "
        "main then shows in the motion, where Core Animation would have kept going in the render server.",
        "Commit motion to Core Animation (CASpringAnimation, keyframes, UIView.animate with springs). Keep any "
        "per-frame clocks in one module, listed in allow_paths.",
        default=False,
    ),
    RuleSpec(
        "uikit-animate-swiftui-animation", "motion",
        "UIView.animate with a SwiftUI Animation",
        "UIView.animate(_ animation: Animation) and UIViewRepresentable context.animate run the animation in the "
        "app process, ticking on main, not as a Core Animation commit in the render server.",
        "Use UIView.animate(springDuration:bounce:) or a CASpringAnimation.",
    ),
    RuleSpec(
        "animatable-layout-thrash", "motion",
        "An Animatable view or modifier drives layout per frame",
        "animatableData interpolates on main and re-runs body each frame. Using it for frame, padding, mask, blur "
        "or glass relays out (or re-renders) the subtree every frame.",
        "Animate transforms: scaleEffect, offset, opacity.",
    ),
    RuleSpec(
        "text-bounds-animated", "motion",
        "Text size or text frame interpolated by an animation",
        "Animating a font or a label's frame re-lays-out and re-renders the text every frame, and glyphs jump "
        "between line breaks.",
        "Lay the text out at its final size, then animate a transform (scale, translation) of its layer.",
    ),
    # --- concurrency -------------------------------------------------------------------------------------------
    RuleSpec(
        "unbounded-opqueue", "concurrency",
        "OperationQueue without maxConcurrentOperationCount",
        "An unbounded queue spawns as many threads as it has work, which competes with the render thread for CPU.",
        "Set maxConcurrentOperationCount, or use structured concurrency.",
    ),
    RuleSpec(
        "mainactor-low-priority-task", "concurrency",
        "Main-actor Task given a low priority",
        "A main-actor task always runs on main; a low priority doesn't move it off main, it just lets it be starved "
        "and then run at an unpredictable moment, often during the next gesture.",
        "Do the work in a nonisolated task at that priority and hop to main only to assign.",
    ),
    RuleSpec(
        "inline-detached-task-value", "concurrency",
        "Detached task awaited inline without a cancellation handle",
        "Task.detached { … }.value can't be cancelled by the caller's task, so work for a screen that already left "
        "keeps running and competes with the one on screen.",
        "Keep the Task handle and cancel it, or use a child task (async let, a task group) that inherits cancellation.",
    ),
)

RULE_BY_ID: dict[str, RuleSpec] = {r.id: r for r in RULES}
RULE_ORDER: dict[str, int] = {r.id: i for i, r in enumerate(RULES)}
