# `animatable-layout-thrash`

An Animatable view or modifier drives layout per frame. Category: motion; on by default.

## What it flags

`.frame`, `.padding`, `.mask`, `.blur` and `.glassEffect` in the `body` of a type that conforms to `Animatable` or declares `animatableData`.

## Why it costs frames

animatableData interpolates on main and re-runs body each frame. Using it for frame, padding, mask, blur or glass relays out (or re-renders) the subtree every frame.

## Bad

```swift
struct Grow: ViewModifier, Animatable {
    var progress: CGFloat
    var animatableData: CGFloat {
        get { progress }
        set { progress = newValue }
    }
    func body(content: Content) -> some View {
        content.frame(height: 200 * progress)
    }
}
```

## Good

```swift
struct Grow: ViewModifier {
    var progress: CGFloat
    func body(content: Content) -> some View {
        content.scaleEffect(x: 1, y: progress, anchor: .top)
    }
}
```

## Fix

Animate transforms: scaleEffect, offset, opacity.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow animatable-layout-thrash <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
