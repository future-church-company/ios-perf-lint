# `view-per-item`

One UIView created per data item in a loop. Category: lists; off by default (turn it on with `enable` in the config).

## What it flags

A `UIView`, `UILabel`, `UIButton` (or a subclass of one) constructed inside a `for`, `while`, `forEach` or `map` over data in a view or view controller. Small fixed loops (`0..<4`) and static arrays are skipped.

## Why it costs frames

A view per word, mark or note means a layer, a layout node and an accessibility element each. Hundreds of them cost layout and commit time on every change.

## Bad

```swift
final class TagsView: UIView {
    func show(_ tags: [String]) {
        for tag in tags {
            let label = UILabel()
            label.text = tag
            addSubview(label)
        }
    }
}
```

## Good

```swift
final class TagsView: UIView {
    private let label = UILabel()
    func show(_ tags: [String]) {
        label.text = tags.joined(separator: "  ·  ")
    }
}
```

## Fix

Draw items as text runs or CALayers in one view, and expose them as UIAccessibilityElements.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow view-per-item <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
