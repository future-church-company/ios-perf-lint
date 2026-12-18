# `list-reload-not-diffed`

Whole-list reload where a diff applies. Category: lists; on by default.

## What it flags

`reloadData()` on a collection or table view, `reloadItems`, `reloadSections`, `applySnapshotUsingReloadData`, and `.id(token)` on a `List`, `ForEach`, `ScrollView` or lazy stack where the token is a UUID, a date or a reload counter.

## Why it costs frames

reloadData, reloadItems, applySnapshotUsingReloadData and .id(token) on a list throw away every cell and rebuild what's visible, losing scroll position and animations.

## Bad

```swift
final class InboxController: UIViewController {
    let collectionView = UICollectionView(frame: .zero, collectionViewLayout: UICollectionViewFlowLayout())
    func messagesChanged() {
        collectionView.reloadData()
    }
}
```

## Good

```swift
final class InboxController: UIViewController {
    var dataSource: UICollectionViewDiffableDataSource<Int, Message.ID>!
    func messagesChanged(_ changed: [Message.ID]) {
        var snapshot = dataSource.snapshot()
        snapshot.reconfigureItems(changed)
        dataSource.apply(snapshot, animatingDifferences: false)
    }
}
```

## Fix

Apply a diffable snapshot keyed by content id and reconfigureItems for rows whose content changed.

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow list-reload-not-diffed <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
