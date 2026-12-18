# `draw-hierarchy-on-main`

A view hierarchy drawn into a bitmap on main. Category: main thread; on by default.

## What it flags

`drawHierarchy(in:afterScreenUpdates:)` and `snapshotView(afterScreenUpdates: true)`.

## Why it costs frames

drawHierarchy and snapshotView(afterScreenUpdates: true) force a synchronous commit and render of the whole subtree: often 20 ms or more for a full screen.

## Bad

```swift
func snapshot(of view: UIView) -> UIImage {
    UIGraphicsImageRenderer(bounds: view.bounds).image { _ in
        view.drawHierarchy(in: view.bounds, afterScreenUpdates: true)
    }
}
```

## Good

```swift
func snapshot(of view: UIView) -> UIView? {
    view.snapshotView(afterScreenUpdates: false)
}
```

## Fix

Use snapshotView(afterScreenUpdates: false), or reuse the layer itself in the transition.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow draw-hierarchy-on-main <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
