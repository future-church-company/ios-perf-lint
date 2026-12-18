# `unbounded-opqueue`

OperationQueue without maxConcurrentOperationCount. Category: concurrency; on by default.

## What it flags

`OperationQueue()` with no `maxConcurrentOperationCount` set in the same scope.

## Why it costs frames

An unbounded queue spawns as many threads as it has work, which competes with the render thread for CPU.

## Bad

```swift
final class Thumbnails {
    func makeQueue() -> OperationQueue {
        let queue = OperationQueue()
        queue.qualityOfService = .utility
        return queue
    }
}
```

## Good

```swift
final class Thumbnails {
    func makeQueue() -> OperationQueue {
        let queue = OperationQueue()
        queue.maxConcurrentOperationCount = 2
        queue.qualityOfService = .utility
        return queue
    }
}
```

## Fix

Set maxConcurrentOperationCount, or use structured concurrency.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow unbounded-opqueue <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
