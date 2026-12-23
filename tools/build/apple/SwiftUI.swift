// Only the outside of the parts of SwiftUI and Combine that the app uses, written after Apple's public documentation: names, arguments
// and types, no contents. With it a Linux machine can check the app's code for mistakes (tools/build/typecheck.sh); nothing here
// gets into the app.
import Foundation

// MARK: data
struct ObservableObjectPublisher { func send() {} }
protocol ObservableObject: AnyObject {}
extension ObservableObject { var objectWillChange: ObservableObjectPublisher { ObservableObjectPublisher() } }
@propertyWrapper struct Published<V> {
    struct Publisher {}
    var wrappedValue: V
    init(wrappedValue: V) { self.wrappedValue = wrappedValue }
    var projectedValue: Publisher { Publisher() }
}
@propertyWrapper @dynamicMemberLookup struct Binding<V> {
    init(get: @escaping () -> V, set: @escaping (V) -> Void) { fatalError() }
    var wrappedValue: V { get { fatalError() } nonmutating set {} }
    var projectedValue: Binding<V> { self }
    subscript<T>(dynamicMember k: WritableKeyPath<V, T>) -> Binding<T> { fatalError() }
    static func constant(_ v: V) -> Binding<V> { fatalError() }
}
@dynamicMemberLookup struct ObjectWrapper<O: ObservableObject> {
    subscript<T>(dynamicMember k: ReferenceWritableKeyPath<O, T>) -> Binding<T> { fatalError() }
}
@propertyWrapper struct State<V> {
    init(wrappedValue: V) {}
    init(initialValue: V) {}
    var wrappedValue: V { get { fatalError() } nonmutating set {} }
    var projectedValue: Binding<V> { fatalError() }
}
extension State where V: ExpressibleByNilLiteral { init() {} }
@propertyWrapper struct StateObject<O: ObservableObject> {
    init(wrappedValue: @autoclosure @escaping () -> O) {}
    var wrappedValue: O { fatalError() }
    var projectedValue: ObjectWrapper<O> { fatalError() }
}
@propertyWrapper struct ObservedObject<O: ObservableObject> {
    init(wrappedValue: O) {}
    var wrappedValue: O { get { fatalError() } set {} }
    var projectedValue: ObjectWrapper<O> { fatalError() }
}
@propertyWrapper struct EnvironmentObject<O: ObservableObject> {
    init() {}
    var wrappedValue: O { fatalError() }
    var projectedValue: ObjectWrapper<O> { fatalError() }
}
struct DismissAction { func callAsFunction() {} }
struct OpenURLAction { func callAsFunction(_ u: URL) {} }
struct EnvironmentValues { var dismiss: DismissAction { DismissAction() }; var openURL: OpenURLAction { OpenURLAction() }; var displayScale: CGFloat = 3 }
@propertyWrapper struct Environment<V> { init(_ k: KeyPath<EnvironmentValues, V>) {}; var wrappedValue: V { fatalError() } }
@propertyWrapper struct AppStorage<V> {
    var wrappedValue: V { get { fatalError() } nonmutating set {} }
    var projectedValue: Binding<V> { fatalError() }
}
extension AppStorage where V == Bool { init(wrappedValue: V, _ key: String, store: UserDefaults? = nil) {} }
extension AppStorage where V == String { init(wrappedValue: V, _ key: String, store: UserDefaults? = nil) {} }
extension AppStorage where V == Int { init(wrappedValue: V, _ key: String, store: UserDefaults? = nil) {} }
extension AppStorage where V == Double { init(wrappedValue: V, _ key: String, store: UserDefaults? = nil) {} }

// MARK: views
protocol View { associatedtype Body: View; @ViewBuilder var body: Body { get } }
extension Never: View { var body: Never { fatalError() } }
protocol Primitive: View where Body == Never {}
extension Primitive { var body: Never { fatalError() } }
extension Optional: View where Wrapped: View { var body: Never { fatalError() } }
struct EmptyView: Primitive {}
struct AnyView: Primitive { init<V: View>(_ v: V) {} }
struct TupleView<T>: Primitive {}
struct EitherView<A: View, B: View>: Primitive {}
@resultBuilder enum ViewBuilder {
    static func buildExpression<C: View>(_ c: C) -> C { c }
    static func buildBlock() -> EmptyView { EmptyView() }
    static func buildBlock<C: View>(_ c: C) -> C { c }
    static func buildBlock<each C: View>(_ c: repeat each C) -> TupleView<(repeat each C)> { TupleView() }
    static func buildIf<C: View>(_ c: C?) -> C? { c }
    static func buildEither<A: View, B: View>(first: A) -> EitherView<A, B> { EitherView() }
    static func buildEither<A: View, B: View>(second: B) -> EitherView<A, B> { EitherView() }
    static func buildLimitedAvailability<C: View>(_ c: C) -> AnyView { AnyView(c) }
}
protocol ViewModifier { associatedtype Body: View; typealias Content = ModifierContent; @ViewBuilder func body(content: Content) -> Body }
struct ModifierContent: Primitive {}
protocol App { associatedtype Body: Scene; @SceneBuilder var body: Body { get }; init() }
extension App { static func main() {} }
protocol Scene {}
struct WindowGroup<C: View>: Scene { init(@ViewBuilder content: () -> C) {} }
@resultBuilder enum SceneBuilder { static func buildBlock<S: Scene>(_ s: S) -> S { s } }

struct Alignment: Equatable {
    static let center = Alignment(), leading = Alignment(), trailing = Alignment(), top = Alignment(), bottom = Alignment(), topLeading = Alignment()
    static let topTrailing = Alignment(), bottomLeading = Alignment(), bottomTrailing = Alignment()
}
struct HorizontalAlignment { static let leading = Self(), center = Self(), trailing = Self() }
struct VerticalAlignment { static let top = Self(), center = Self(), bottom = Self(), firstTextBaseline = Self(), lastTextBaseline = Self() }
enum Edge { case top, leading, bottom, trailing
    struct Set: OptionSet { let rawValue: Int; static let top = Set(rawValue: 1), leading = Set(rawValue: 2), bottom = Set(rawValue: 4), trailing = Set(rawValue: 8), horizontal: Set = [.leading, .trailing], vertical: Set = [.top, .bottom], all: Set = [.horizontal, .vertical] } }
struct EdgeInsets { init(top: CGFloat, leading: CGFloat, bottom: CGFloat, trailing: CGFloat) {} }
struct Angle { static func degrees(_ d: Double) -> Angle { Angle() }; static func radians(_ d: Double) -> Angle { Angle() }; static let zero = Angle() }
struct UnitPoint { static let center = Self(), top = Self(), bottom = Self(), leading = Self(), trailing = Self(), topLeading = Self(), topTrailing = Self(), bottomLeading = Self(), bottomTrailing = Self(); var x: CGFloat = 0, y: CGFloat = 0 }
struct Axis { struct Set: OptionSet { let rawValue: Int; static let horizontal = Set(rawValue: 1), vertical = Set(rawValue: 2) } }

protocol ShapeStyle {}
struct Color: ShapeStyle, Primitive, Hashable {
    enum RGBColorSpace { case sRGB, displayP3, sRGBLinear }
    init(red: Double, green: Double, blue: Double, opacity: Double = 1) {}
    init(_ s: RGBColorSpace, red: Double, green: Double, blue: Double, opacity: Double = 1) {}
    init(white: Double, opacity: Double = 1) {}
    static let red = Color(white: 0), green = Color(white: 0), orange = Color(white: 0), yellow = Color(white: 0), blue = Color(white: 0), white = Color(white: 1), black = Color(white: 0), gray = Color(white: 0), clear = Color(white: 0), primary = Color(white: 0), secondary = Color(white: 0), accentColor = Color(white: 0), cyan = Color(white: 0)
    func opacity(_ o: Double) -> Color { self }
}
struct HierarchicalShapeStyle: ShapeStyle {}
extension ShapeStyle where Self == HierarchicalShapeStyle { static var secondary: Self { Self() }; static var primary: Self { Self() } }
extension ShapeStyle where Self == Color {
    static var red: Color { fatalError() }; static var green: Color { fatalError() }; static var orange: Color { fatalError() }; static var white: Color { fatalError() }
    static var black: Color { fatalError() }; static var clear: Color { fatalError() }; static var gray: Color { fatalError() }; static var yellow: Color { fatalError() }
}
struct LinearGradient: ShapeStyle, Primitive { init(colors: [Color], startPoint: UnitPoint, endPoint: UnitPoint) {} }
struct StrokeStyle { init(lineWidth: CGFloat = 1, lineCap: CGLineCap = .butt, lineJoin: CGLineJoin = .miter, miterLimit: CGFloat = 10, dash: [CGFloat] = [], dashPhase: CGFloat = 0) {} }
struct Font {
    struct Weight { static let regular = Weight(), medium = Weight(), semibold = Weight(), bold = Weight(), heavy = Weight(), black = Weight(), light = Weight() }
    enum Design { case `default`, monospaced, rounded, serif }
    enum TextStyle { case body, caption, caption2, footnote, headline, title }
    static func system(size: CGFloat, weight: Weight? = nil, design: Design? = nil) -> Font { Font() }
    static func system(_ s: TextStyle, design: Design? = nil, weight: Weight? = nil) -> Font { Font() }
    static let body = Font(), caption = Font(), caption2 = Font(), footnote = Font(), headline = Font(), subheadline = Font(), title = Font(), title2 = Font(), title3 = Font(), callout = Font()
    func monospacedDigit() -> Font { self }
    func weight(_ w: Weight) -> Font { self }
    func bold() -> Font { self }
}
struct LocalizedStringKey: ExpressibleByStringInterpolation {
    init(stringLiteral v: String) {}
    init(stringInterpolation: StringInterpolation) {}
    struct StringInterpolation: StringInterpolationProtocol {
        init(literalCapacity: Int, interpolationCount: Int) {}
        mutating func appendLiteral(_ s: String) {}
        mutating func appendInterpolation(_ s: String) {}
        mutating func appendInterpolation<T: BinaryInteger>(_ v: T) {}
        mutating func appendInterpolation<T: BinaryFloatingPoint>(_ v: T) {}
        mutating func appendInterpolation(_ d: Date, style: Text.DateStyle) {}
    }
}
struct Text: Primitive {
    struct DateStyle { static let time = Self(), date = Self(), relative = Self(), timer = Self() }
    init(_ k: LocalizedStringKey) {}
    @_disfavoredOverload init<S: StringProtocol>(_ s: S) {}
    init(verbatim: String) {}
    init(_ d: Date, style: DateStyle) {}
    func font(_ f: Font?) -> Text { self }
    func foregroundColor(_ c: Color?) -> Text { self }
    func bold() -> Text { self }
    func monospacedDigit() -> Text { self }
    func fontWeight(_ w: Font.Weight?) -> Text { self }
    static func + (a: Text, b: Text) -> Text { a }
}
struct Image: Primitive {
    init(systemName: String) {}
    init(uiImage: UIImage) {}
    init(decorative: CGImage, scale: CGFloat) {}
    func resizable() -> Image { self }
}
struct Label<T: View, I: View>: Primitive { init(@ViewBuilder title: () -> T, @ViewBuilder icon: () -> I) {} }
extension Label where T == Text, I == Image { init(_ t: LocalizedStringKey, systemImage: String) {}; @_disfavoredOverload init<S: StringProtocol>(_ t: S, systemImage: String) {} }
struct Spacer: Primitive { init(minLength: CGFloat? = nil) {} }
struct Divider: Primitive {}
struct ProgressView: Primitive { init() {}; init(_ t: LocalizedStringKey) {}; init(value: Double?, total: Double = 1) {} }
struct VStack<C: View>: Primitive { init(alignment: HorizontalAlignment = .center, spacing: CGFloat? = nil, @ViewBuilder content: () -> C) {} }
struct HStack<C: View>: Primitive { init(alignment: VerticalAlignment = .center, spacing: CGFloat? = nil, @ViewBuilder content: () -> C) {} }
struct ZStack<C: View>: Primitive { init(alignment: Alignment = .center, @ViewBuilder content: () -> C) {} }
struct Group<C: View>: Primitive { init(@ViewBuilder content: () -> C) {} }
struct ScrollView<C: View>: Primitive { init(_ a: Axis.Set = .vertical, showsIndicators: Bool = true, @ViewBuilder content: () -> C) {} }
struct NavigationView<C: View>: Primitive { init(@ViewBuilder content: () -> C) {} }
struct Form<C: View>: Primitive { init(@ViewBuilder content: () -> C) {} }
struct List<C: View>: Primitive { init(@ViewBuilder content: () -> C) {} }
struct GridItem { enum Size { case fixed(CGFloat), flexible(minimum: CGFloat = 10, maximum: CGFloat = .infinity), adaptive(minimum: CGFloat, maximum: CGFloat = .infinity) }; init(_ s: Size = .flexible(), spacing: CGFloat? = nil, alignment: Alignment? = nil) {} }
struct LazyVGrid<C: View>: Primitive { init(columns: [GridItem], alignment: HorizontalAlignment = .center, spacing: CGFloat? = nil, @ViewBuilder content: () -> C) {} }
struct Section<P: View, C: View, F: View>: Primitive { init(@ViewBuilder content: () -> C, @ViewBuilder header: () -> P, @ViewBuilder footer: () -> F) {} }
extension Section where F == EmptyView { init(@ViewBuilder content: () -> C, @ViewBuilder header: () -> P) {} }
extension Section where P == EmptyView { init(@ViewBuilder content: () -> C, @ViewBuilder footer: () -> F) {} }
extension Section where P == EmptyView, F == EmptyView { init(@ViewBuilder content: () -> C) {} }
extension Section where P == Text, F == EmptyView { init(_ t: LocalizedStringKey, @ViewBuilder content: () -> C) {}; @_disfavoredOverload init<S: StringProtocol>(_ t: S, @ViewBuilder content: () -> C) {} }
struct ForEach<D: RandomAccessCollection, ID: Hashable, C>: View {
    var body: Never { fatalError() }
}
extension ForEach where C: View {
    init(_ d: D, id: KeyPath<D.Element, ID>, @ViewBuilder content: @escaping (D.Element) -> C) {}
}
extension ForEach where C: View, D.Element: Identifiable, ID == D.Element.ID { init(_ d: D, @ViewBuilder content: @escaping (D.Element) -> C) {} }
extension ForEach where C: View, D == Range<Int>, ID == Int { init(_ d: Range<Int>, @ViewBuilder content: @escaping (Int) -> C) {} }
struct ButtonRole { static let destructive = ButtonRole(), cancel = ButtonRole() }
struct Button<L: View>: Primitive {
    init(action: @escaping () -> Void, @ViewBuilder label: () -> L) {}
    init(role: ButtonRole?, action: @escaping () -> Void, @ViewBuilder label: () -> L) {}
}
extension Button where L == Text {
    init(_ t: LocalizedStringKey, action: @escaping () -> Void) {}
    @_disfavoredOverload init<S: StringProtocol>(_ t: S, action: @escaping () -> Void) {}
    init(_ t: LocalizedStringKey, role: ButtonRole?, action: @escaping () -> Void) {}
    @_disfavoredOverload init<S: StringProtocol>(_ t: S, role: ButtonRole?, action: @escaping () -> Void) {}
}
struct Menu<L: View, C: View>: Primitive { init(@ViewBuilder content: () -> C, @ViewBuilder label: () -> L) {}; init(@ViewBuilder content: () -> C, @ViewBuilder label: () -> L, primaryAction: @escaping () -> Void) {} }
extension Menu where L == Text { init(_ t: LocalizedStringKey, @ViewBuilder content: () -> C) {} }
struct Link<L: View>: Primitive { init(destination: URL, @ViewBuilder label: () -> L) {} }
struct Toggle<L: View>: Primitive { init(isOn: Binding<Bool>, @ViewBuilder label: () -> L) {} }
extension Toggle where L == Text { init(_ t: LocalizedStringKey, isOn: Binding<Bool>) {}; @_disfavoredOverload init<S: StringProtocol>(_ t: S, isOn: Binding<Bool>) {} }
struct Picker<L: View, V: Hashable, C: View>: Primitive { init(selection: Binding<V>, @ViewBuilder content: () -> C, @ViewBuilder label: () -> L) {} }
extension Picker where L == Text { init(_ t: LocalizedStringKey, selection: Binding<V>, @ViewBuilder content: () -> C) {} }
struct TextField<L: View>: Primitive {}
extension TextField where L == Text { init(_ t: LocalizedStringKey, text: Binding<String>) {}; @_disfavoredOverload init<S: StringProtocol>(_ t: S, text: Binding<String>) {} }
struct GeometryProxy { var size: CGSize { .zero }; func frame(in s: CoordinateSpace) -> CGRect { .zero } }
enum CoordinateSpace { case global, local, named(AnyHashable) }
struct GeometryReader<C: View>: Primitive { init(@ViewBuilder content: @escaping (GeometryProxy) -> C) {} }
protocol PreferenceKey { associatedtype Value; static var defaultValue: Value { get }; static func reduce(value: inout Value, nextValue: () -> Value) }

protocol TimelineSchedule {}
struct PeriodicTimelineSchedule: TimelineSchedule {}
struct AnimationTimelineSchedule: TimelineSchedule {}
extension TimelineSchedule where Self == PeriodicTimelineSchedule { static func periodic(from: Date, by: TimeInterval) -> PeriodicTimelineSchedule { Self() } }
extension TimelineSchedule where Self == AnimationTimelineSchedule { static var animation: AnimationTimelineSchedule { Self() }; static func animation(minimumInterval: Double? = nil, paused: Bool = false) -> AnimationTimelineSchedule { Self() } }
struct TimelineView<S: TimelineSchedule, C: View>: Primitive { struct Context { let date: Date }; init(_ s: S, @ViewBuilder content: @escaping (TimelineViewDefaultContext) -> C) {} }
typealias TimelineViewDefaultContext = TimelineView<PeriodicTimelineSchedule, Never>.Context

// MARK: drawing
enum CGLineCap { case butt, round, square }
enum CGLineJoin { case miter, round, bevel }
struct Path: Shape, Equatable {
    init() {}
    init(_ r: CGRect) {}
    init(ellipseIn: CGRect) {}
    init(roundedRect: CGRect, cornerRadius: CGFloat) {}
    init(_ f: (inout Path) -> Void) {}
    mutating func move(to: CGPoint) {}
    mutating func addLine(to: CGPoint) {}
    mutating func addLines(_ p: [CGPoint]) {}
    mutating func addRect(_ r: CGRect) {}
    mutating func addEllipse(in: CGRect) {}
    mutating func addRoundedRect(in: CGRect, cornerSize: CGSize) {}
    mutating func addArc(center: CGPoint, radius: CGFloat, startAngle: Angle, endAngle: Angle, clockwise: Bool) {}
    mutating func addPath(_ p: Path) {}
    mutating func closeSubpath() {}
    func path(in r: CGRect) -> Path { self }
}
protocol Shape: View { func path(in r: CGRect) -> Path }
extension Shape { var body: Never { fatalError() } }
extension Shape {
    func fill<S: ShapeStyle>(_ s: S) -> some View { self }
    func stroke<S: ShapeStyle>(_ s: S, lineWidth: CGFloat = 1) -> some View { self }
    func stroke<S: ShapeStyle>(_ s: S, style: StrokeStyle) -> some View { self }
}
struct Rectangle: Shape { func path(in r: CGRect) -> Path { Path() } }
struct Circle: Shape { func path(in r: CGRect) -> Path { Path() } }
struct Ellipse: Shape { func path(in r: CGRect) -> Path { Path() } }
struct Capsule: Shape { func path(in r: CGRect) -> Path { Path() } }
struct RoundedRectangle: Shape { init(cornerRadius: CGFloat) {}; func path(in r: CGRect) -> Path { Path() } }
struct GraphicsContext {
    struct Shading { static func color(_ c: Color) -> Shading { Shading() } }
    var opacity: Double = 1
    func fill(_ p: Path, with s: Shading) {}
    func stroke(_ p: Path, with s: Shading, lineWidth: CGFloat = 1) {}
    func stroke(_ p: Path, with s: Shading, style: StrokeStyle) {}
    func draw(_ t: Text, at: CGPoint, anchor: UnitPoint = .center) {}
    mutating func translateBy(x: CGFloat, y: CGFloat) {}
    mutating func rotate(by: Angle) {}
    mutating func scaleBy(x: CGFloat, y: CGFloat) {}
    mutating func clip(to: Path) {}
}
struct Canvas: Primitive { init(opaque: Bool = false, rendersAsynchronously: Bool = false, renderer: @escaping (inout GraphicsContext, CGSize) -> Void) {} }

// MARK: gestures
protocol Gesture { associatedtype Value }
struct ChangedGesture<G: Gesture>: Gesture { typealias Value = G.Value }
struct ExclusiveGesture<A: Gesture, B: Gesture>: Gesture { enum Value { case first(A.Value), second(B.Value) } }
extension Gesture {
    func onEnded(_ f: @escaping (Value) -> Void) -> ChangedGesture<Self> { ChangedGesture() }
    func exclusively<O: Gesture>(before o: O) -> ExclusiveGesture<Self, O> { ExclusiveGesture() }
}
extension Gesture where Value: Equatable { func onChanged(_ f: @escaping (Value) -> Void) -> ChangedGesture<Self> { ChangedGesture() } }
struct SpatialTapGesture: Gesture { struct Value: Equatable { var location: CGPoint }; init(count: Int = 1) {} }
struct DragGesture: Gesture { struct Value: Equatable { var location: CGPoint, startLocation: CGPoint, translation: CGSize }; init(minimumDistance: CGFloat = 10) {} }

// MARK: modifiers
enum Visibility { case automatic, visible, hidden }
enum ColorScheme { case light, dark }
enum ContentMode { case fit, fill }
enum TextAlignment { case leading, center, trailing }
struct Animation { static func easeOut(duration: Double) -> Animation { Animation() }; static func linear(duration: Double) -> Animation { Animation() }; static let `default` = Animation() }
struct AnyTransition { static let identity = AnyTransition(), opacity = AnyTransition() }
struct TextInputAutocapitalization { static var never: Self { Self() }; static var characters: Self { Self() } }
struct NavigationBarItem { enum TitleDisplayMode { case automatic, inline, large } }
protocol PrimitiveButtonStyle {}
struct PlainButtonStyle: PrimitiveButtonStyle {}
struct BorderedProminentButtonStyle: PrimitiveButtonStyle {}
struct BorderedButtonStyle: PrimitiveButtonStyle {}
extension PrimitiveButtonStyle where Self == PlainButtonStyle { static var plain: Self { Self() } }
extension PrimitiveButtonStyle where Self == BorderedProminentButtonStyle { static var borderedProminent: Self { Self() } }
extension PrimitiveButtonStyle where Self == BorderedButtonStyle { static var bordered: Self { Self() } }
protocol TextSelectability {}
struct EnabledTextSelectability: TextSelectability {}
extension TextSelectability where Self == EnabledTextSelectability { static var enabled: Self { Self() } }
struct ToolbarItemPlacement { static let confirmationAction = Self(), cancellationAction = Self(), primaryAction = Self(), automatic = Self() }
protocol ToolbarContent {}
struct ToolbarItem<C: View>: ToolbarContent { init(placement: ToolbarItemPlacement = .automatic, @ViewBuilder content: () -> C) {} }
struct ToolbarGroup: ToolbarContent {}
@resultBuilder enum ToolbarContentBuilder {
    static func buildExpression<C: ToolbarContent>(_ c: C) -> C { c }
    static func buildBlock<C: ToolbarContent>(_ c: C) -> C { c }
    static func buildBlock<each C: ToolbarContent>(_ c: repeat each C) -> ToolbarGroup { ToolbarGroup() }
}
extension View {
    func modifier<M: ViewModifier>(_ m: M) -> some View { self }
    func font(_ f: Font?) -> some View { self }
    func foregroundColor(_ c: Color?) -> some View { self }
    func opacity(_ o: Double) -> some View { self }
    func padding(_ e: Edge.Set = .all, _ l: CGFloat? = nil) -> some View { self }
    func padding(_ l: CGFloat) -> some View { self }
    func frame(width: CGFloat? = nil, height: CGFloat? = nil, alignment: Alignment = .center) -> some View { self }
    func frame(minWidth: CGFloat? = nil, idealWidth: CGFloat? = nil, maxWidth: CGFloat? = nil, minHeight: CGFloat? = nil, idealHeight: CGFloat? = nil, maxHeight: CGFloat? = nil, alignment: Alignment = .center) -> some View { self }
    func position(_ p: CGPoint) -> some View { self }
    func position(x: CGFloat = 0, y: CGFloat = 0) -> some View { self }
    func offset(x: CGFloat = 0, y: CGFloat = 0) -> some View { self }
    func background<V: View>(_ v: V, alignment: Alignment = .center) -> some View { self }
    func background<V: View>(alignment: Alignment = .center, @ViewBuilder content: () -> V) -> some View { self }
    @_disfavoredOverload func background<S: ShapeStyle>(_ s: S) -> some View { self }
    func overlay<V: View>(_ v: V, alignment: Alignment = .center) -> some View { self }
    func overlay<V: View>(alignment: Alignment = .center, @ViewBuilder content: () -> V) -> some View { self }
    func tint(_ c: Color?) -> some View { self }
    func lineLimit(_ n: Int?) -> some View { self }
    func minimumScaleFactor(_ f: CGFloat) -> some View { self }
    func multilineTextAlignment(_ a: TextAlignment) -> some View { self }
    func monospacedDigit() -> some View { self }
    func fixedSize() -> some View { self }
    func fixedSize(horizontal: Bool, vertical: Bool) -> some View { self }
    func scaledToFit() -> some View { self }
    func scaledToFill() -> some View { self }
    func aspectRatio(_ r: CGFloat? = nil, contentMode: ContentMode) -> some View { self }
    func clipped() -> some View { self }
    func clipShape<S: Shape>(_ s: S) -> some View { self }
    func contentShape<S: Shape>(_ s: S) -> some View { self }
    func shadow(color: Color = .black, radius: CGFloat, x: CGFloat = 0, y: CGFloat = 0) -> some View { self }
    func rotationEffect(_ a: Angle, anchor: UnitPoint = .center) -> some View { self }
    func scaleEffect(_ s: CGFloat, anchor: UnitPoint = .center) -> some View { self }
    func allowsHitTesting(_ b: Bool) -> some View { self }
    func disabled(_ b: Bool) -> some View { self }
    func ignoresSafeArea() -> some View { self }
    func zIndex(_ z: Double) -> some View { self }
    func id<I: Hashable>(_ i: I) -> some View { self }
    func tag<V: Hashable>(_ v: V) -> some View { self }
    func gesture<G: Gesture>(_ g: G) -> some View { self }
    func onTapGesture(count: Int = 1, perform: @escaping () -> Void) -> some View { self }
    func onAppear(perform: (() -> Void)? = nil) -> some View { self }
    func onDisappear(perform: (() -> Void)? = nil) -> some View { self }
    func onChange<V: Equatable>(of v: V, perform: @escaping (V) -> Void) -> some View { self }
    func preference<K: PreferenceKey>(key: K.Type, value: K.Value) -> some View { self }
    func onPreferenceChange<K: PreferenceKey>(_ k: K.Type, perform: @escaping (K.Value) -> Void) -> some View where K.Value: Equatable { self }
    func environmentObject<O: ObservableObject>(_ o: O) -> some View { self }
    func sheet<C: View>(isPresented: Binding<Bool>, onDismiss: (() -> Void)? = nil, @ViewBuilder content: @escaping () -> C) -> some View { self }
    func sheet<I: Identifiable, C: View>(item: Binding<I?>, onDismiss: (() -> Void)? = nil, @ViewBuilder content: @escaping (I) -> C) -> some View { self }
    func confirmationDialog<A: View>(_ t: LocalizedStringKey, isPresented: Binding<Bool>, titleVisibility: Visibility = .automatic, @ViewBuilder actions: () -> A) -> some View { self }
    func animation<V: Equatable>(_ a: Animation?, value: V) -> some View { self }
    func transition(_ t: AnyTransition) -> some View { self }
    func buttonStyle<S: PrimitiveButtonStyle>(_ s: S) -> some View { self }
    func textSelection<S: TextSelectability>(_ s: S) -> some View { self }
    func textInputAutocapitalization(_ a: TextInputAutocapitalization?) -> some View { self }
    func autocorrectionDisabled(_ b: Bool = true) -> some View { self }
    func keyboardType(_ k: UIKeyboardType) -> some View { self }
    func navigationTitle(_ t: LocalizedStringKey) -> some View { self }
    @_disfavoredOverload func navigationTitle<S: StringProtocol>(_ t: S) -> some View { self }
    func navigationBarTitleDisplayMode(_ m: NavigationBarItem.TitleDisplayMode) -> some View { self }
    func toolbar<C: ToolbarContent>(@ToolbarContentBuilder content: () -> C) -> some View { self }
    func preferredColorScheme(_ c: ColorScheme?) -> some View { self }
    func statusBarHidden(_ b: Bool = true) -> some View { self }
    func persistentSystemOverlays(_ v: Visibility) -> some View { self }
    func accessibilityLabel(_ t: LocalizedStringKey) -> some View { self }
    @_disfavoredOverload func accessibilityLabel<S: StringProtocol>(_ t: S) -> some View { self }
    func accessibilityIdentifier(_ s: String) -> some View { self }
    func accessibilityHidden(_ b: Bool) -> some View { self }
}
struct ViewRepresentableContext<V> {}
protocol UIViewRepresentable: View where Body == Never {
    associatedtype UIViewType: UIView
    typealias Context = ViewRepresentableContext<Self>
    func makeUIView(context: Context) -> UIViewType
    func updateUIView(_ v: UIViewType, context: Context)
}
extension UIViewRepresentable { var body: Never { fatalError() } }
