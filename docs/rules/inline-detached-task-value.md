# `inline-detached-task-value`

Detached task awaited inline without a cancellation handle. Category: concurrency; on by default.

## What it flags

`Task.detached { … }.value` awaited inline.

## Why it costs frames

Task.detached { … }.value can't be cancelled by the caller's task, so work for a screen that already left keeps running and competes with the one on screen.

## Bad

```swift
func thumbnail(for url: URL) async -> UIImage? {
    await Task.detached { render(url) }.value
}
```

## Good

```swift
func thumbnail(for url: URL) async -> UIImage? {
    async let image = render(url)
    return await image
}
```

## Fix

Keep the Task handle and cancel it, or use a child task (async let, a task group) that inherits cancellation.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow inline-detached-task-value <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
