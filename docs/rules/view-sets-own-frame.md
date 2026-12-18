# `view-sets-own-frame`

A UIView or CALayer writes its own geometry. Category: layout; off by default (turn it on with `enable` in the config).

## What it flags

A `UIView` or `CALayer` subclass assigning its own `frame`, `bounds` or `center` outside `init`.

## Why it costs frames

A view that sets its own frame, bounds or center fights its parent's layout. The two passes undo each other, and you get extra layout passes or a one-frame jump.

## Bad

```swift
final class Toast: UIView {
    func show(in container: CGRect) {
        frame = CGRect(x: 16, y: container.maxY - 80, width: container.width - 32, height: 56)
    }
}
```

## Good

```swift
final class ToastHost: UIView {
    let toast = UIView()
    override func layoutSubviews() {
        super.layoutSubviews()
        toast.frame = CGRect(x: 16, y: bounds.maxY - 80, width: bounds.width - 32, height: 56)
    }
}
```

## Fix

Let the parent place it (layoutSubviews of the parent, or constraints).

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow view-sets-own-frame <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
