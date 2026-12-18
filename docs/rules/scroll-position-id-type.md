# `scroll-position-id-type`

ScrollPosition(idType:) in SwiftUI. Category: layout; on by default.

## What it flags

`ScrollPosition(idType:)`.

## Why it costs frames

ScrollPosition(idType:) feeds the visible item back into layout, and we've seen it loop layout on large lists until the app hung.

## Bad

```swift
struct Timeline: View {
    @State private var position = ScrollPosition(idType: Post.ID.self)
    let posts: [Post]
    var body: some View {
        ScrollView { LazyVStack { ForEach(posts) { PostRow(post: $0) } } }
            .scrollPosition($position)
    }
}
```

## Good

```swift
struct Timeline: View {
    let posts: [Post]
    @State private var offset: CGFloat = 0
    var body: some View {
        ScrollView { LazyVStack { ForEach(posts) { PostRow(post: $0) } } }
            .onScrollGeometryChange(for: CGFloat.self, of: { $0.contentOffset.y }) { _, y in offset = y }
    }
}
```

## Fix

Track position with onScrollGeometryChange or a UIKit scroll view, keyed by a stable content id.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow scroll-position-id-type <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
