# `offscreen-pass`

A new offscreen pass (mask, shadow without a path, filter, group opacity, rasterizing). Category: GPU; on by default.

## What it flags

Every site that adds an offscreen pass: `mask`/`maskView`, `shouldRasterize = true`, `filters`/`backgroundFilters`, `allowsGroupOpacity = true`, a layer shadow with no `shadowPath` in its type, and SwiftUI `.mask`, `.shadow`, `.blur`, `.compositingGroup()`, `.drawingGroup()` and `.luminanceToAlpha()`.

## Why it costs frames

Each offscreen pass makes the GPU render a layer subtree into a separate buffer and composite it back. In our lab traces a scrolling screen spent 81% of its frame time on the GPU at 27-52 offscreen passes a frame.

## Bad

```swift
final class CardView: UIView {
    override init(frame: CGRect) {
        super.init(frame: frame)
        layer.shadowOpacity = 0.2
        layer.shadowRadius = 8
    }
    required init?(coder: NSCoder) { fatalError() }
}
```

## Good

```swift
final class CardView: UIView {
    override init(frame: CGRect) {
        super.init(frame: frame)
        layer.shadowOpacity = 0.2
        layer.shadowRadius = 8
    }
    required init?(coder: NSCoder) { fatalError() }
    override func layoutSubviews() {
        super.layoutSubviews()
        layer.shadowPath = UIBezierPath(roundedRect: bounds, cornerRadius: 12).cgPath
    }
}
```

## Fix

Give shadows a shadowPath, replace masks with a cornerRadius or a pre-masked image, fade with per-layer opacity, and drop filters from anything that moves. Allow the ones you keep, with a reason.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow offscreen-pass <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
