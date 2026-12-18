# `sync-io-in-render`

Synchronous disk, JSON or SQLite I/O in a render path. Category: main thread; on by default.

## What it flags

`Data(contentsOf:)`, `String(contentsOf:)`, `FileManager.contents(atPath:)`, `JSONDecoder().decode` and `sqlite3_*` calls inside a SwiftUI `body`, `layoutSubviews`, `scrollViewDidScroll` or `draw(_:)`.

## Why it costs frames

body, layoutSubviews, scrollViewDidScroll and draw run inside the frame. Disk and decode time there comes straight out of the 8.33 ms budget, and it varies with the device's storage load.

## Bad

```swift
struct AvatarView: View {
    let url: URL
    var body: some View {
        let data = try? Data(contentsOf: url)
        return Image(uiImage: UIImage(data: data ?? Data()) ?? UIImage())
    }
}
```

## Good

```swift
struct AvatarView: View {
    let image: UIImage  // decoded off main by the model that owns it
    var body: some View {
        Image(uiImage: image)
    }
}
```

## Fix

Read and decode off main once, keep the result, and hand the view the finished value.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow sync-io-in-render <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
