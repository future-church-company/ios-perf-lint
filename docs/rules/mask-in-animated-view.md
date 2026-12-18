# `mask-in-animated-view`

SwiftUI .mask in an animated, gesture-driven or scrolling view. Category: GPU; on by default.

## What it flags

SwiftUI `.mask` in a view that animates, takes a gesture, or sits inside a list or scroll view.

## Why it costs frames

A mask is an offscreen pass, and in a moving view it is redone every frame.

## Bad

```swift
struct Reveal: View {
    @State private var shown = false
    var body: some View {
        Photo()
            .mask { LinearGradient(colors: [.clear, .black], startPoint: .top, endPoint: .bottom) }
            .offset(y: shown ? 0 : 40)
            .animation(.spring, value: shown)
    }
}
```

## Good

```swift
struct Reveal: View {
    @State private var shown = false
    var body: some View {
        Photo()
            .clipShape(RoundedRectangle(cornerRadius: 12))
            .offset(y: shown ? 0 : 40)
            .animation(.spring, value: shown)
    }
}
```

## Fix

Use a CAGradientLayer mask on a layer that does not change, a clipShape, or no mask during motion.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow mask-in-animated-view <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
