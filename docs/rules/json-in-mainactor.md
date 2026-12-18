# `json-in-mainactor`

JSON or property-list coding on the main actor. Category: main thread; on by default.

## What it flags

`JSONDecoder`/`JSONEncoder`/`PropertyListDecoder`/`PropertyListEncoder` coding and `JSONSerialization` in code the main actor runs: views, `@MainActor` types and their extensions, `MainActor.run` closures.

## Why it costs frames

Decoding scales with the payload, and payloads grow. A decode that takes 2 ms on today's data takes 20 ms on next year's.

## Bad

```swift
@MainActor
final class FeedModel {
    var items: [Item] = []
    func restore(_ data: Data) {
        items = (try? JSONDecoder().decode([Item].self, from: data)) ?? []
    }
}
```

## Good

```swift
@MainActor
final class FeedModel {
    var items: [Item] = []
    func restore(_ data: Data) async {
        items = await Self.decode(data)
    }
    nonisolated private static func decode(_ data: Data) async -> [Item] {
        (try? JSONDecoder().decode([Item].self, from: data)) ?? []
    }
}
```

## Fix

Decode in a nonisolated or @concurrent function, or on the actor that owns the data; main assigns the result.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow json-in-mainactor <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
