# `glass-effect-animated-size`

.glassEffect with an animated or variable frame. Category: GPU; on by default.

## What it flags

`.glassEffect(...)` on a view whose `.frame` depends on animated or gesture-driven state, or inside a lazy container or an `Animatable` type.

## Why it costs frames

Liquid Glass re-tessellates its shape when its size changes. Animating the frame of a glass view rebuilds it on every frame.

## Bad

```swift
struct Pill: View {
    @State private var expanded = false
    var body: some View {
        Text("Filter")
            .frame(width: expanded ? 160 : 60)
            .glassEffect(.regular, in: Capsule())
            .animation(.spring, value: expanded)
    }
}
```

## Good

```swift
struct Pill: View {
    @State private var expanded = false
    var body: some View {
        Text("Filter")
            .frame(width: 160)
            .glassEffect(.regular, in: Capsule())
            .scaleEffect(expanded ? 1 : 0.4, anchor: .leading)
            .animation(.spring, value: expanded)
    }
}
```

## Fix

Keep the glass view's frame fixed and animate a transform (scale or offset) instead.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow glass-effect-animated-size <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
