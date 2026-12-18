# `uikit-animate-swiftui-animation`

UIView.animate with a SwiftUI Animation. Category: motion; on by default.

## What it flags

`UIView.animate(_:changes:)` with a SwiftUI `Animation` (`.spring`, `.smooth`, …) and `context.animate` in a `UIViewRepresentable`.

## Why it costs frames

UIView.animate(_ animation: Animation) and UIViewRepresentable context.animate run the animation in the app process, ticking on main, not as a Core Animation commit in the render server.

## Bad

```swift
func expand(_ view: UIView) {
    UIView.animate(.spring(duration: 0.4)) {
        view.transform = .identity
    }
}
```

## Good

```swift
func expand(_ view: UIView) {
    UIView.animate(springDuration: 0.4, bounce: 0) {
        view.transform = .identity
    }
}
```

## Fix

Use UIView.animate(springDuration:bounce:) or a CASpringAnimation.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow uikit-animate-swiftui-animation <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
