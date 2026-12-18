# `scroll-hotpath-thrash`

Uncached layout query in a scroll or layout callback. Category: layout; on by default.

## What it flags

`intrinsicContentSize`, `.convert(`, `sizeThatFits` and `layoutIfNeeded()` inside `scrollViewDidScroll` or `layoutSubviews`, unless guarded by a bounds or size cache check.

## Why it costs frames

intrinsicContentSize, convert, sizeThatFits and layoutIfNeeded inside scrollViewDidScroll or layoutSubviews force layout work every frame of a scroll.

## Bad

```swift
final class Header: NSObject, UIScrollViewDelegate {
    func scrollViewDidScroll(_ scrollView: UIScrollView) {
        let point = titleView.convert(titleView.bounds.origin, to: nil)
        fade(point.y)
    }
}
```

## Good

```swift
final class Header: NSObject, UIScrollViewDelegate {
    var titleBottom: CGFloat = 0  // measured once, after layout
    func scrollViewDidScroll(_ scrollView: UIScrollView) {
        fade(titleBottom - scrollView.contentOffset.y)
    }
}
```

## Fix

Cache the result by bounds or content, or guard so it runs only when the input changed.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow scroll-hotpath-thrash <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
