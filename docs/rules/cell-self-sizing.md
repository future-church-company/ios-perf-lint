# `cell-self-sizing`

Self-sizing collection view cells. Category: lists; on by default.

## What it flags

`UICollectionLayoutListConfiguration`, `.estimated(...)` dimensions, `estimatedItemSize`, `UICollectionViewFlowLayout.automaticSize` and `selfSizingInvalidation`, unless the file overrides `preferredLayoutAttributesFitting` without calling super.

## Why it costs frames

Self-sizing runs a full Auto Layout pass per cell as it appears, and the estimated-to-real size correction moves the content under the finger.

## Bad

```swift
func makeLayout() -> UICollectionViewLayout {
    let size = NSCollectionLayoutSize(widthDimension: .fractionalWidth(1), heightDimension: .estimated(60))
    let item = NSCollectionLayoutItem(layoutSize: size)
    let group = NSCollectionLayoutGroup.vertical(layoutSize: size, subitems: [item])
    return UICollectionViewCompositionalLayout(section: NSCollectionLayoutSection(group: group))
}
```

## Good

```swift
func makeLayout(rowHeight: CGFloat) -> UICollectionViewLayout {
    let size = NSCollectionLayoutSize(widthDimension: .fractionalWidth(1), heightDimension: .absolute(rowHeight))
    let item = NSCollectionLayoutItem(layoutSize: size)
    let group = NSCollectionLayoutGroup.vertical(layoutSize: size, subitems: [item])
    return UICollectionViewCompositionalLayout(section: NSCollectionLayoutSection(group: group))
}
```

## Fix

Compute row heights off main from the row value and return them from the layout (or preferredLayoutAttributesFitting without calling super).

## When it's fine

The check is static, so it can't see everything: a site it flags may be off main, run once, or be cached somewhere it
can't follow. Say why on the line or the line above, and the hit goes away:

```swift
// ios-perf-lint:allow cell-self-sizing <why this one is fine>
```

A reason is required: an allow comment without one doesn't count. To skip a whole file or folder, list it under
`[rules.allow_paths]` in `.ios-perf-lint.toml`.
