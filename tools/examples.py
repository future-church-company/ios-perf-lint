# SPDX-License-Identifier: CC0-1.0 OR 0BSD
"""A bad and a good example per rule. tests/test_examples.py checks that each bad one is flagged by its rule and each
good one is not; tools/gen_docs.py prints them on the rule's page."""

EXAMPLES: dict[str, tuple[str, str]] = {
    "main-thread-block": (
        """
func loadSync() -> Data? {
    let done = DispatchSemaphore(value: 0)
    var result: Data?
    api.fetch { data in result = data; done.signal() }
    done.wait()
    return result
}
""",
        """
func load() async -> Data? {
    await withCheckedContinuation { continuation in
        api.fetch { data in continuation.resume(returning: data) }
    }
}
""",
    ),
    "timed-dispatch-wait": (
        """
func flush() {
    let group = DispatchGroup()
    for item in pending { group.enter(); upload(item) { group.leave() } }
    _ = group.wait(timeout: .now() + 0.5)
}
""",
        """
func flush() async {
    await withTaskGroup(of: Void.self) { group in
        for item in pending { group.addTask { await upload(item) } }
    }
}
""",
    ),
    "sync-io-in-render": (
        """
struct AvatarView: View {
    let url: URL
    var body: some View {
        let data = try? Data(contentsOf: url)
        return Image(uiImage: UIImage(data: data ?? Data()) ?? UIImage())
    }
}
""",
        """
struct AvatarView: View {
    let image: UIImage  // decoded off main by the model that owns it
    var body: some View {
        Image(uiImage: image)
    }
}
""",
    ),
    "formatter-in-body": (
        """
struct DateLabel: View {
    let date: Date
    var body: some View {
        let formatter = DateFormatter()
        formatter.dateStyle = .medium
        return Text(formatter.string(from: date))
    }
}
""",
        """
struct DateLabel: View {
    private static let formatter: DateFormatter = {
        let f = DateFormatter()
        f.dateStyle = .medium
        return f
    }()
    let date: Date
    var body: some View {
        Text(Self.formatter.string(from: date))
    }
}
""",
    ),
    "formatter-or-regex-not-cached": (
        """
enum Prices {
    static func label(_ value: Decimal) -> String {
        let f = NumberFormatter()
        f.numberStyle = .currency
        return f.string(for: value) ?? ""
    }
}
""",
        """
enum Prices {
    private static let currency: NumberFormatter = {
        let f = NumberFormatter()
        f.numberStyle = .currency
        return f
    }()
    static func label(_ value: Decimal) -> String {
        currency.string(for: value) ?? ""
    }
}
""",
    ),
    "json-in-mainactor": (
        """
@MainActor
final class FeedModel {
    var items: [Item] = []
    func restore(_ data: Data) {
        items = (try? JSONDecoder().decode([Item].self, from: data)) ?? []
    }
}
""",
        """
@MainActor
final class FeedModel {
    var items: [Item] = []
    func restore(_ data: Data) async {
        items = await Self.decode(data)
    }
    nonisolated private static func decode(_ data: Data) async -> [Item] {
        (try? JSONDecoder().decode([Item].self, from: data)) ?? []
    }
}
""",
    ),
    "blocking-work-on-main": (
        """
@MainActor
final class CacheScreen {
    func clear(_ url: URL) {
        try? FileManager.default.removeItem(at: url)
    }
}
""",
        """
@MainActor
final class CacheScreen {
    func clear(_ url: URL) async {
        await Self.remove(url)
    }
    nonisolated private static func remove(_ url: URL) async {
        try? FileManager.default.removeItem(at: url)
    }
}
""",
    ),
    "image-decode-on-main": (
        """
@MainActor
final class PhotoCell: UICollectionViewCell {
    let imageView = UIImageView()
    func show(_ data: Data) {
        imageView.image = UIImage(data: data)
    }
}
""",
        """
@MainActor
final class PhotoCell: UICollectionViewCell {
    let imageView = UIImageView()
    func show(_ data: Data) async {
        imageView.image = await Self.thumbnail(data, size: bounds.size)
    }
    nonisolated private static func thumbnail(_ data: Data, size: CGSize) async -> UIImage? {
        await UIImage(data: data)?.byPreparingThumbnail(ofSize: size)
    }
}
""",
    ),
    "text-measure-on-main": (
        """
final class CommentCell: UICollectionViewCell {
    func height(for text: NSAttributedString, width: CGFloat) -> CGFloat {
        text.boundingRect(with: CGSize(width: width, height: .greatestFiniteMagnitude),
                          options: .usesLineFragmentOrigin, context: nil).height
    }
}
""",
        """
struct CommentRow: Sendable {
    let id: String
    let text: NSAttributedString
    let height: CGFloat  // measured off main when the row is built
}

nonisolated func makeRow(id: String, text: NSAttributedString, width: CGFloat) -> CommentRow {
    let h = text.boundingRect(with: CGSize(width: width, height: .greatestFiniteMagnitude),
                              options: .usesLineFragmentOrigin, context: nil).height
    return CommentRow(id: id, text: text, height: h)
}
""",
    ),
    "graphics-context-in-render": (
        """
struct Badge: View {
    let count: Int
    var body: some View {
        let renderer = UIGraphicsImageRenderer(size: CGSize(width: 24, height: 24))
        let image = renderer.image { _ in draw(count) }
        return Image(uiImage: image)
    }
}
""",
        """
struct Badge: View {
    let image: UIImage  // rendered once, off main, and cached by count
    var body: some View {
        Image(uiImage: image)
    }
}
""",
    ),
    "raster-in-layout": (
        """
final class ChartView: UIView {
    override func layoutSubviews() {
        super.layoutSubviews()
        let image = UIGraphicsImageRenderer(size: bounds.size).image { ctx in drawBars(in: ctx.cgContext) }
        layer.contents = image.cgImage
    }
}
""",
        """
final class ChartView: UIView {
    var rendered: CGImage? {  // rendered off main by the model at this size
        didSet { layer.contents = rendered }
    }
}
""",
    ),
    "draw-hierarchy-on-main": (
        """
func snapshot(of view: UIView) -> UIImage {
    UIGraphicsImageRenderer(bounds: view.bounds).image { _ in
        view.drawHierarchy(in: view.bounds, afterScreenUpdates: true)
    }
}
""",
        """
func snapshot(of view: UIView) -> UIView? {
    view.snapshotView(afterScreenUpdates: false)
}
""",
    ),
    "decode-in-progress-callback": (
        """
final class Downloads {
    var rows: [Row] = []
    func updateProgress(_ bytes: Int) {
        let manifest = try? JSONDecoder().decode(Manifest.self, from: Data(contentsOf: manifestURL))
        rows = manifest?.rows(received: bytes) ?? []
    }
}
""",
        """
final class Downloads {
    var rows: [Row] = []
    func updateProgress(_ bytes: Int) {
        rows = rows.map { $0.with(received: bytes) }
    }
}
""",
    ),
    "offscreen-pass": (
        """
final class CardView: UIView {
    override init(frame: CGRect) {
        super.init(frame: frame)
        layer.shadowOpacity = 0.2
        layer.shadowRadius = 8
    }
    required init?(coder: NSCoder) { fatalError() }
}
""",
        """
final class CardView: UIView {
    override init(frame: CGRect) {
        super.init(frame: frame)
        layer.shadowOpacity = 0.2
        layer.shadowRadius = 8
    }
    required init?(coder: NSCoder) { fatalError() }
    override func layoutSubviews() {
        super.layoutSubviews()
        layer.shadowPath = UIBezierPath(roundedRect: bounds, cornerRadius: 12).cgPath
    }
}
""",
    ),
    "scrollview-blur-or-shadow": (
        """
struct Feed: View {
    let posts: [Post]
    var body: some View {
        ScrollView {
            LazyVStack {
                ForEach(posts) { post in
                    PostCard(post: post)
                        .shadow(radius: 6)
                }
            }
        }
    }
}
""",
        """
struct Feed: View {
    let posts: [Post]
    var body: some View {
        ScrollView {
            LazyVStack {
                ForEach(posts) { post in
                    PostCard(post: post)
                        .background(Image("card-shadow").resizable())  // a pre-rendered shadow
                }
            }
        }
    }
}
""",
    ),
    "mask-in-animated-view": (
        """
struct Reveal: View {
    @State private var shown = false
    var body: some View {
        Photo()
            .mask { LinearGradient(colors: [.clear, .black], startPoint: .top, endPoint: .bottom) }
            .offset(y: shown ? 0 : 40)
            .animation(.spring, value: shown)
    }
}
""",
        """
struct Reveal: View {
    @State private var shown = false
    var body: some View {
        Photo()
            .clipShape(RoundedRectangle(cornerRadius: 12))
            .offset(y: shown ? 0 : 40)
            .animation(.spring, value: shown)
    }
}
""",
    ),
    "glass-effect-animated-size": (
        """
struct Pill: View {
    @State private var expanded = false
    var body: some View {
        Text("Filter")
            .frame(width: expanded ? 160 : 60)
            .glassEffect(.regular, in: Capsule())
            .animation(.spring, value: expanded)
    }
}
""",
        """
struct Pill: View {
    @State private var expanded = false
    var body: some View {
        Text("Filter")
            .frame(width: 160)
            .glassEffect(.regular, in: Capsule())
            .scaleEffect(expanded ? 1 : 0.4, anchor: .leading)
            .animation(.spring, value: expanded)
    }
}
""",
    ),
    "cell-self-sizing": (
        """
func makeLayout() -> UICollectionViewLayout {
    let size = NSCollectionLayoutSize(widthDimension: .fractionalWidth(1), heightDimension: .estimated(60))
    let item = NSCollectionLayoutItem(layoutSize: size)
    let group = NSCollectionLayoutGroup.vertical(layoutSize: size, subitems: [item])
    return UICollectionViewCompositionalLayout(section: NSCollectionLayoutSection(group: group))
}
""",
        """
func makeLayout(rowHeight: CGFloat) -> UICollectionViewLayout {
    let size = NSCollectionLayoutSize(widthDimension: .fractionalWidth(1), heightDimension: .absolute(rowHeight))
    let item = NSCollectionLayoutItem(layoutSize: size)
    let group = NSCollectionLayoutGroup.vertical(layoutSize: size, subitems: [item])
    return UICollectionViewCompositionalLayout(section: NSCollectionLayoutSection(group: group))
}
""",
    ),
    "cell-config-does-work": (
        """
func makeRegistration() -> UICollectionView.CellRegistration<UserCell, String> {
    UICollectionView.CellRegistration<UserCell, String> { cell, _, id in
        Task { cell.user = await api.user(id) }
    }
}
""",
        """
func makeRegistration() -> UICollectionView.CellRegistration<UserCell, UserRow> {
    UICollectionView.CellRegistration<UserCell, UserRow> { cell, _, row in
        cell.row = row  // the row was built and fetched before the snapshot was applied
    }
}
""",
    ),
    "list-reload-not-diffed": (
        """
final class InboxController: UIViewController {
    let collectionView = UICollectionView(frame: .zero, collectionViewLayout: UICollectionViewFlowLayout())
    func messagesChanged() {
        collectionView.reloadData()
    }
}
""",
        """
final class InboxController: UIViewController {
    var dataSource: UICollectionViewDiffableDataSource<Int, Message.ID>!
    func messagesChanged(_ changed: [Message.ID]) {
        var snapshot = dataSource.snapshot()
        snapshot.reconfigureItems(changed)
        dataSource.apply(snapshot, animatingDifferences: false)
    }
}
""",
    ),
    "view-per-item": (
        """
final class TagsView: UIView {
    func show(_ tags: [String]) {
        for tag in tags {
            let label = UILabel()
            label.text = tag
            addSubview(label)
        }
    }
}
""",
        """
final class TagsView: UIView {
    private let label = UILabel()
    func show(_ tags: [String]) {
        label.text = tags.joined(separator: "  ·  ")
    }
}
""",
    ),
    "scroll-hotpath-thrash": (
        """
final class Header: NSObject, UIScrollViewDelegate {
    func scrollViewDidScroll(_ scrollView: UIScrollView) {
        let point = titleView.convert(titleView.bounds.origin, to: nil)
        fade(point.y)
    }
}
""",
        """
final class Header: NSObject, UIScrollViewDelegate {
    var titleBottom: CGFloat = 0  // measured once, after layout
    func scrollViewDidScroll(_ scrollView: UIScrollView) {
        fade(titleBottom - scrollView.contentOffset.y)
    }
}
""",
    ),
    "layout-invalidates-self": (
        """
final class BadgeView: UIView {
    override func layoutSubviews() {
        super.layoutSubviews()
        label.sizeToFit()
        invalidateIntrinsicContentSize()
    }
}
""",
        """
final class BadgeView: UIView {
    var text = "" {
        didSet { label.text = text; invalidateIntrinsicContentSize() }
    }
    override func layoutSubviews() {
        super.layoutSubviews()
        label.frame = bounds
    }
}
""",
    ),
    "view-sets-own-frame": (
        """
final class Toast: UIView {
    func show(in container: CGRect) {
        frame = CGRect(x: 16, y: container.maxY - 80, width: container.width - 32, height: 56)
    }
}
""",
        """
final class ToastHost: UIView {
    let toast = UIView()
    override func layoutSubviews() {
        super.layoutSubviews()
        toast.frame = CGRect(x: 16, y: bounds.maxY - 80, width: bounds.width - 32, height: 56)
    }
}
""",
    ),
    "scroll-position-id-type": (
        """
struct Timeline: View {
    @State private var position = ScrollPosition(idType: Post.ID.self)
    let posts: [Post]
    var body: some View {
        ScrollView { LazyVStack { ForEach(posts) { PostRow(post: $0) } } }
            .scrollPosition($position)
    }
}
""",
        """
struct Timeline: View {
    let posts: [Post]
    @State private var offset: CGFloat = 0
    var body: some View {
        ScrollView { LazyVStack { ForEach(posts) { PostRow(post: $0) } } }
            .onScrollGeometryChange(for: CGFloat.self, of: { $0.contentOffset.y }) { _, y in offset = y }
    }
}
""",
    ),
    "displaylink-120hz": (
        """
final class Ticker {
    func start() {
        let link = CADisplayLink(target: self, selector: #selector(tick))
        link.add(to: .main, forMode: .common)
    }
    @objc func tick(_ link: CADisplayLink) {}
}
""",
        """
final class Ticker {
    func start() {
        let link = CADisplayLink(target: self, selector: #selector(tick))
        link.preferredFrameRateRange = CAFrameRateRange(minimum: 80, maximum: 120, preferred: 120)
        link.add(to: .main, forMode: .common)
    }
    @objc func tick(_ link: CADisplayLink) {}
}
""",
    ),
    "motion-clock-on-main": (
        """
struct Spinner: View {
    var body: some View {
        TimelineView(.animation) { context in
            Arc().rotationEffect(.degrees(context.date.timeIntervalSince1970 * 360))
        }
    }
}
""",
        """
struct Spinner: View {
    @State private var spinning = false
    var body: some View {
        Arc()
            .rotationEffect(.degrees(spinning ? 360 : 0))
            .animation(.linear(duration: 1).repeatForever(autoreverses: false), value: spinning)
            .onAppear { spinning = true }
    }
}
""",
    ),
    "uikit-animate-swiftui-animation": (
        """
func expand(_ view: UIView) {
    UIView.animate(.spring(duration: 0.4)) {
        view.transform = .identity
    }
}
""",
        """
func expand(_ view: UIView) {
    UIView.animate(springDuration: 0.4, bounce: 0) {
        view.transform = .identity
    }
}
""",
    ),
    "animatable-layout-thrash": (
        """
struct Grow: ViewModifier, Animatable {
    var progress: CGFloat
    var animatableData: CGFloat {
        get { progress }
        set { progress = newValue }
    }
    func body(content: Content) -> some View {
        content.frame(height: 200 * progress)
    }
}
""",
        """
struct Grow: ViewModifier {
    var progress: CGFloat
    func body(content: Content) -> some View {
        content.scaleEffect(x: 1, y: progress, anchor: .top)
    }
}
""",
    ),
    "text-bounds-animated": (
        """
struct Title: View {
    @State private var large = false
    var body: some View {
        Text("Inbox")
            .font(.system(size: large ? 34 : 17))
            .animation(.smooth, value: large)
    }
}
""",
        """
struct Title: View {
    @State private var large = false
    var body: some View {
        Text("Inbox")
            .font(.system(size: 34))
            .scaleEffect(large ? 1 : 0.5, anchor: .leading)
            .animation(.smooth, value: large)
    }
}
""",
    ),
    "unbounded-opqueue": (
        """
final class Thumbnails {
    func makeQueue() -> OperationQueue {
        let queue = OperationQueue()
        queue.qualityOfService = .utility
        return queue
    }
}
""",
        """
final class Thumbnails {
    func makeQueue() -> OperationQueue {
        let queue = OperationQueue()
        queue.maxConcurrentOperationCount = 2
        queue.qualityOfService = .utility
        return queue
    }
}
""",
    ),
    "mainactor-low-priority-task": (
        """
func warmUp() {
    Task(priority: .background) { @MainActor in
        cache.rebuild()
    }
}
""",
        """
func warmUp() {
    Task.detached(priority: .background) {
        let built = await Cache.build()
        await MainActor.run { cache = built }
    }
}
""",
    ),
    "inline-detached-task-value": (
        """
func thumbnail(for url: URL) async -> UIImage? {
    await Task.detached { render(url) }.value
}
""",
        """
func thumbnail(for url: URL) async -> UIImage? {
    async let image = render(url)
    return await image
}
""",
    ),
}
