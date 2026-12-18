# `formatter-or-regex-not-cached`

Formatter or regex built outside a static or cached holder. Category: main thread; on by default.

## What it flags

Formatters, `NSRegularExpression`, `NSDataDetector` and Swift `Regex` values built anywhere but a `static let`, a lazy property or a cache.

## Why it costs frames

The same set-up cost as formatter-in-body, paid wherever the function runs: often per row or per update.

## Bad

```swift
enum Prices {
    static func label(_ value: Decimal) -> String {
        let f = NumberFormatter()
        f.numberStyle = .currency
        return f.string(for: value) ?? ""
    }
}
```

## Good

```swift
enum Prices {
    private static let currency: NumberFormatter = {
        let f = NumberFormatter()
        f.numberStyle = .currency
        return f
    }()
    static func label(_ value: Decimal) -> String {
        currency.string(for: value) ?? ""
    }
}
```

## Fix

Keep formatters and compiled regexes in a static let or a cache keyed by their configuration.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow formatter-or-regex-not-cached <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
