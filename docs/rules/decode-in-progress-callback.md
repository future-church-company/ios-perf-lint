# `decode-in-progress-callback`

File read or decode reachable from a progress callback. Category: main thread; on by default.

## What it flags

A file read or a JSON/plist decode reachable from a progress callback (a func named `*Progress*`/`report*`, or a `progress:` closure), following calls four deep across files.

## Why it costs frames

Progress callbacks fire many times a second. A file read or decode on that path multiplies by the tick rate; in our app it froze the UI during downloads.

## Bad

```swift
final class Downloads {
    var rows: [Row] = []
    func updateProgress(_ bytes: Int) {
        let manifest = try? JSONDecoder().decode(Manifest.self, from: Data(contentsOf: manifestURL))
        rows = manifest?.rows(received: bytes) ?? []
    }
}
```

## Good

```swift
final class Downloads {
    var rows: [Row] = []
    func updateProgress(_ bytes: Int) {
        rows = rows.map { $0.with(received: bytes) }
    }
}
```

## Fix

Hold the decoded state, publish only the changed field on each tick, and throttle ticks to a few per second.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow decode-in-progress-callback <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
