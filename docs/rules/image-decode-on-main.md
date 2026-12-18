# `image-decode-on-main`

Full-size image decode on the main thread. Category: main thread; on by default.

## What it flags

`UIImage(data:)`, `UIImage(contentsOfFile:)` and `CGImageSourceCreateImageAtIndex` in main-actor code that never prepares the image for display (`byPreparingForDisplay`, `preparingThumbnail`, `CGImageSourceCreateThumbnailAtIndex`).

## Why it costs frames

UIImage(data:) and CGImageSourceCreateImageAtIndex decode lazily on first draw, at full size, on main. A 12 MP photo is about 48 MB of pixels to decode for one frame.

## Bad

```swift
@MainActor
final class PhotoCell: UICollectionViewCell {
    let imageView = UIImageView()
    func show(_ data: Data) {
        imageView.image = UIImage(data: data)
    }
}
```

## Good

```swift
@MainActor
final class PhotoCell: UICollectionViewCell {
    let imageView = UIImageView()
    func show(_ data: Data) async {
        imageView.image = await Self.thumbnail(data, size: bounds.size)
    }
    nonisolated private static func thumbnail(_ data: Data, size: CGSize) async -> UIImage? {
        await UIImage(data: data)?.byPreparingThumbnail(ofSize: size)
    }
}
```

## Fix

Decode a thumbnail off main (CGImageSourceCreateThumbnailAtIndex, preparingThumbnail(of:), byPreparingForDisplay()) and assign the prepared image.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow image-decode-on-main <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
