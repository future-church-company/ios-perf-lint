# `main-thread-block`

Unbounded semaphore wait or blocking sleep. Category: main thread; on by default.

## What it flags

`Thread.sleep`, `sleep()`/`usleep()`, and `DispatchSemaphore.wait()` with no timeout, anywhere in app code.

## Why it costs frames

A thread that sleeps or waits on a semaphore without a timeout misses every frame until it wakes; on the main thread that is a freeze, and a watchdog kill if it lasts.

## Bad

```swift
func loadSync() -> Data? {
    let done = DispatchSemaphore(value: 0)
    var result: Data?
    api.fetch { data in result = data; done.signal() }
    done.wait()
    return result
}
```

## Good

```swift
func load() async -> Data? {
    await withCheckedContinuation { continuation in
        api.fetch { data in continuation.resume(returning: data) }
    }
}
```

## Fix

Suspend instead (async/await, a continuation, a callback). If it must block, do it off main with a timeout.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow main-thread-block <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
