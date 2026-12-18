# `raster-in-layout`

CPU rasterizing in layout, a body, a hosted update or an ungated .task. Category: main thread; on by default.

## What it flags

Image renderers, `ImageRenderer`, `CGContext`, `CIFilter` output and `drawHierarchy` reached from `layoutSubviews`, `viewDidLayoutSubviews`, `updateUIView`, a SwiftUI `body` or a `.task` that doesn't wait for the scroll to settle (following same-file calls two deep), and `draw(_:)` overrides in views.

## Why it costs frames

Drawing into a bitmap on main (renderers, ImageRenderer, CIFilter output, draw(_:) overrides) is CPU work proportional to pixels, repeated on every layout pass that triggers it.

## Bad

```swift
final class ChartView: UIView {
    override func layoutSubviews() {
        super.layoutSubviews()
        let image = UIGraphicsImageRenderer(size: bounds.size).image { ctx in drawBars(in: ctx.cgContext) }
        layer.contents = image.cgImage
    }
}
```

## Good

```swift
final class ChartView: UIView {
    var rendered: CGImage? {  // rendered off main by the model at this size
        didSet { layer.contents = rendered }
    }
}
```

## Fix

Rasterize off main, cache the CGImage, and assign it to layer.contents. Prefer layers to draw(_:).

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow raster-in-layout <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
