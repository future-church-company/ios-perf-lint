# `text-measure-on-main`

Text measured on the main thread. Category: main thread; on by default.

## What it flags

`boundingRect(with:)`, `size(withAttributes:)`, Core Text framesetters and lines, `ensureLayout` and `sizeThatFits` on labels and text views, in main-actor code that doesn't read the result from a cache.

## Why it costs frames

boundingRect, CTFramesetter and sizeThatFits on labels run a full text layout. A list measuring rows as they appear pays it inside the scroll frame, per row.

## Bad

```swift
final class CommentCell: UICollectionViewCell {
    func height(for text: NSAttributedString, width: CGFloat) -> CGFloat {
        text.boundingRect(with: CGSize(width: width, height: .greatestFiniteMagnitude),
                          options: .usesLineFragmentOrigin, context: nil).height
    }
}
```

## Good

```swift
struct CommentRow: Sendable {
    let id: String
    let text: NSAttributedString
    let height: CGFloat  // measured off main when the row is built
}

nonisolated func makeRow(id: String, text: NSAttributedString, width: CGFloat) -> CommentRow {
    let h = text.boundingRect(with: CGSize(width: width, height: .greatestFiniteMagnitude),
                              options: .usesLineFragmentOrigin, context: nil).height
    return CommentRow(id: id, text: text, height: h)
}
```

## Fix

Measure off main when the row value is built and cache heights by (id, width).

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow text-measure-on-main <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
