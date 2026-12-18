# `blocking-work-on-main`

Blocking file, database or Keychain work on the main actor. Category: main thread; on by default.

## What it flags

`Data(contentsOf:)`, `.write(to:)`, `FileManager` file operations, `FileHandle`, `SecItem*` Keychain calls, GRDB writes and `AVSpeechSynthesizer` set-up in main-actor code.

## Why it costs frames

File system calls, database writes and Keychain queries can block for tens of milliseconds under I/O pressure, and they hold main while they do.

## Bad

```swift
@MainActor
final class CacheScreen {
    func clear(_ url: URL) {
        try? FileManager.default.removeItem(at: url)
    }
}
```

## Good

```swift
@MainActor
final class CacheScreen {
    func clear(_ url: URL) async {
        await Self.remove(url)
    }
    nonisolated private static func remove(_ url: URL) async {
        try? FileManager.default.removeItem(at: url)
    }
}
```

## Fix

Move the call to a background actor or a detached task and assign the result on main.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow blocking-work-on-main <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
