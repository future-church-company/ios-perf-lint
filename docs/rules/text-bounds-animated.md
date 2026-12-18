# `text-bounds-animated`

Text size or text frame interpolated by an animation. Category: motion; on by default.

## What it flags

A `.font`, `.lineLimit` or `.minimumScaleFactor` in an `Animatable` body; a `.font` that reads animated state; a font, frame or text-container size written inside a UIKit animation block on a label or text view.

## Why it costs frames

Animating a font or a label's frame re-lays-out and re-renders the text every frame, and glyphs jump between line breaks.

## Bad

```swift
struct Title: View {
    @State private var large = false
    var body: some View {
        Text("Inbox")
            .font(.system(size: large ? 34 : 17))
            .animation(.smooth, value: large)
    }
}
```

## Good

```swift
struct Title: View {
    @State private var large = false
    var body: some View {
        Text("Inbox")
            .font(.system(size: 34))
            .scaleEffect(large ? 1 : 0.5, anchor: .leading)
            .animation(.smooth, value: large)
    }
}
```

## Fix

Lay the text out at its final size, then animate a transform (scale, translation) of its layer.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow text-bounds-animated <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
