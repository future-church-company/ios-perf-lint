# `cell-config-does-work`

Cell configuration does more than assign. Category: lists; on by default.

## What it flags

`await`, `Task {}`, decoders, `layoutIfNeeded()`, attributed-string building, SQLite and configured store calls, image decodes, text measuring and rasterizing inside a cell registration, `cellForItemAt`, `willDisplay`, a cell's `configure` method or a `UIHostingConfiguration`, one call deep.

## Why it costs frames

Cell registration, cellForItemAt and willDisplay run inside the scroll frame for every cell that appears. An await, a store read, a decode, a measurement or a raster there is paid per cell.

## Bad

```swift
func makeRegistration() -> UICollectionView.CellRegistration<UserCell, String> {
    UICollectionView.CellRegistration<UserCell, String> { cell, _, id in
        Task { cell.user = await api.user(id) }
    }
}
```

## Good

```swift
func makeRegistration() -> UICollectionView.CellRegistration<UserCell, UserRow> {
    UICollectionView.CellRegistration<UserCell, UserRow> { cell, _, row in
        cell.row = row  // the row was built and fetched before the snapshot was applied
    }
}
```

## Fix

Configure from a finished row value only. Prefetch or build the value off main; show a placeholder until it lands.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow cell-config-does-work <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
