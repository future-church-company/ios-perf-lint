# `layout-invalidates-self`

A layout pass invalidates its own layout. Category: layout; on by default.

## What it flags

`setNeedsLayout()`, `setNeedsUpdateConstraints()`, `invalidateIntrinsicContentSize()`, a `preferredContentSize` write, or a write to its own `frame`/`bounds` inside `layoutSubviews`, `layoutSublayers(of:)` or `viewDidLayoutSubviews`.

## Why it costs frames

setNeedsLayout, invalidateIntrinsicContentSize or a frame write inside layoutSubviews schedules another layout pass, which can loop for several passes per frame or never settle.

## Bad

```swift
final class BadgeView: UIView {
    override func layoutSubviews() {
        super.layoutSubviews()
        label.sizeToFit()
        invalidateIntrinsicContentSize()
    }
}
```

## Good

```swift
final class BadgeView: UIView {
    var text = "" {
        didSet { label.text = text; invalidateIntrinsicContentSize() }
    }
    override func layoutSubviews() {
        super.layoutSubviews()
        label.frame = bounds
    }
}
```

## Fix

Compute sizes up front and apply them once; never invalidate from inside the pass that consumes them.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow layout-invalidates-self <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
