# `formatter-in-body`

Formatter or regex built in a render path. Category: main thread; on by default.

## What it flags

`DateFormatter()`, `NumberFormatter()`, `ISO8601DateFormatter()`, `ByteCountFormatter()` and `NSRegularExpression(...)` built inside a SwiftUI `body`, `layoutSubviews`, `scrollViewDidScroll` or `draw(_:)`, unless they're declared static.

## Why it costs frames

DateFormatter, NumberFormatter and NSRegularExpression are expensive to create (locale and ICU set-up); building one per body or per layout pass repeats that work every frame.

## Bad

```swift
struct DateLabel: View {
    let date: Date
    var body: some View {
        let formatter = DateFormatter()
        formatter.dateStyle = .medium
        return Text(formatter.string(from: date))
    }
}
```

## Good

```swift
struct DateLabel: View {
    private static let formatter: DateFormatter = {
        let f = DateFormatter()
        f.dateStyle = .medium
        return f
    }()
    let date: Date
    var body: some View {
        Text(Self.formatter.string(from: date))
    }
}
```

## Fix

Hoist it to a static or cached instance.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow formatter-in-body <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
