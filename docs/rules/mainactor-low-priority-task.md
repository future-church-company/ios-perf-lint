# `mainactor-low-priority-task`

Main-actor Task given a low priority. Category: concurrency; on by default.

## What it flags

`Task(priority: .background/.utility/.low/.medium) { @MainActor in … }` and the same on `Task.detached`.

## Why it costs frames

A main-actor task always runs on main; a low priority doesn't move it off main, it just lets it be starved and then run at an unpredictable moment, often during the next gesture.

## Bad

```swift
func warmUp() {
    Task(priority: .background) { @MainActor in
        cache.rebuild()
    }
}
```

## Good

```swift
func warmUp() {
    Task.detached(priority: .background) {
        let built = await Cache.build()
        await MainActor.run { cache = built }
    }
}
```

## Fix

Do the work in a nonisolated task at that priority and hop to main only to assign.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow mainactor-low-priority-task <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
