# `displaylink-120hz`

CADisplayLink without preferredFrameRateRange. Category: motion; on by default.

## What it flags

`CADisplayLink(...)` with no `preferredFrameRateRange =` within the next six lines.

## Why it costs frames

On ProMotion iPhones a display link without a preferred range is capped at 60 Hz, so the motion it drives runs at half the screen's rate.

## Bad

```swift
final class Ticker {
    func start() {
        let link = CADisplayLink(target: self, selector: #selector(tick))
        link.add(to: .main, forMode: .common)
    }
    @objc func tick(_ link: CADisplayLink) {}
}
```

## Good

```swift
final class Ticker {
    func start() {
        let link = CADisplayLink(target: self, selector: #selector(tick))
        link.preferredFrameRateRange = CAFrameRateRange(minimum: 80, maximum: 120, preferred: 120)
        link.add(to: .main, forMode: .common)
    }
    @objc func tick(_ link: CADisplayLink) {}
}
```

## Fix

Set link.preferredFrameRateRange = CAFrameRateRange(minimum: 80, maximum: 120, preferred: 120) (and the CADisableMinimumFrameDurationOnPhone Info.plist key), or move the motion to Core Animation.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow displaylink-120hz <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
