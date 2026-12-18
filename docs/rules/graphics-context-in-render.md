# `graphics-context-in-render`

Graphics or Core Image context created in a body or scroll callback. Category: main thread; on by default.

## What it flags

`UIGraphicsImageRenderer`, `CGContext` and `CIContext` created inside a SwiftUI `body` or `scrollViewDidScroll`.

## Why it costs frames

UIGraphicsImageRenderer, CGContext and CIContext allocate backing stores and, for Core Image, a GPU pipeline. Creating one per frame stalls both.

## Bad

```swift
struct Badge: View {
    let count: Int
    var body: some View {
        let renderer = UIGraphicsImageRenderer(size: CGSize(width: 24, height: 24))
        let image = renderer.image { _ in draw(count) }
        return Image(uiImage: image)
    }
}
```

## Good

```swift
struct Badge: View {
    let image: UIImage  // rendered once, off main, and cached by count
    var body: some View {
        Image(uiImage: image)
    }
}
```

## Fix

Create the context once and reuse it, or render off main and cache the image.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow graphics-context-in-render <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
