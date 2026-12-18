# `motion-clock-on-main`

Per-frame clock on the main thread. Category: motion; off by default (turn it on with `enable` in the config).

## What it flags

`CADisplayLink`, `TimelineView(.animation)`, `Timer`s that fire at 30 Hz or faster, and per-frame values written into the SwiftUI environment, outside the paths you allow.

## Why it costs frames

CADisplayLink, TimelineView(.animation) and fast Timers run app code every frame on main. Any hitch on main then shows in the motion, where Core Animation would have kept going in the render server.

## Bad

```swift
struct Spinner: View {
    var body: some View {
        TimelineView(.animation) { context in
            Arc().rotationEffect(.degrees(context.date.timeIntervalSince1970 * 360))
        }
    }
}
```

## Good

```swift
struct Spinner: View {
    @State private var spinning = false
    var body: some View {
        Arc()
            .rotationEffect(.degrees(spinning ? 360 : 0))
            .animation(.linear(duration: 1).repeatForever(autoreverses: false), value: spinning)
            .onAppear { spinning = true }
    }
}
```

## Fix

Commit motion to Core Animation (CASpringAnimation, keyframes, UIView.animate with springs). Keep any per-frame clocks in one module, listed in allow_paths.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow motion-clock-on-main <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
