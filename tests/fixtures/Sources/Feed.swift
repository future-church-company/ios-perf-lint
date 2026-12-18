// SPDX-License-Identifier: CC0-1.0 OR 0BSD
// A fixture for the CI smoke run: a few patterns the rules flag.
import UIKit

final class FeedCell: UICollectionViewCell {
    let imageView = UIImageView()

    func show(_ data: Data) {
        imageView.image = UIImage(data: data)
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        let formatter = DateFormatter()
        formatter.dateStyle = .short
        setNeedsLayout()
    }
}
