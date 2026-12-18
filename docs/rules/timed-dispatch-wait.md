# `timed-dispatch-wait`

Timed dispatch wait. Category: main thread; on by default.

## What it flags

`DispatchSemaphore.wait(timeout:)` and `DispatchGroup.wait(timeout:)`/`wait(wallTimeout:)` on a semaphore or group declared in the file.

## Why it costs frames

DispatchSemaphore/DispatchGroup.wait(timeout:) still blocks the calling thread up to the deadline. A 100 ms timeout on main is 12 dropped frames at 120 Hz.

## Bad

```swift
func flush() {
    let group = DispatchGroup()
    for item in pending { group.enter(); upload(item) { group.leave() } }
    _ = group.wait(timeout: .now() + 0.5)
}
```

## Good

```swift
func flush() async {
    await withTaskGroup(of: Void.self) { group in
        for item in pending { group.addTask { await upload(item) } }
    }
}
```

## Fix

Suspend instead, or document with an allow comment why this wait never runs on main.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow timed-dispatch-wait <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
