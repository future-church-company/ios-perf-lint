# `scrollview-blur-or-shadow`

.blur or .shadow inside a lazy list row. Category: GPU; on by default.

## What it flags

`.blur(radius:)` and `.shadow(...)` inside a `List`, `ForEach` or lazy stack row with no `.compositingGroup()`/`.drawingGroup()` nearby.

## Why it costs frames

A SwiftUI blur or shadow is an offscreen pass per row, re-rendered whenever the row moves, so a scrolling list pays it for every visible row on every frame.

## Bad

```swift
struct Feed: View {
    let posts: [Post]
    var body: some View {
        ScrollView {
            LazyVStack {
                ForEach(posts) { post in
                    PostCard(post: post)
                        .shadow(radius: 6)
                }
            }
        }
    }
}
```

## Good

```swift
struct Feed: View {
    let posts: [Post]
    var body: some View {
        ScrollView {
            LazyVStack {
                ForEach(posts) { post in
                    PostCard(post: post)
                        .background(Image("card-shadow").resizable())  // a pre-rendered shadow
                }
            }
        }
    }
}
```

## Fix

Use a pre-rendered shadow image or a flat style. .compositingGroup() at least flattens the row into one pass.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow scrollview-blur-or-shadow <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
