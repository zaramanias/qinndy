/// Widths are logical pixels, supplied by the caller's layout constraints.
abstract final class Responsive {
  static const double tabletBreakpoint = 700;
  static const double desktopBreakpoint = 1100;

  static bool isMobile(double width) => width < tabletBreakpoint;
  static bool isTablet(double width) =>
      width >= tabletBreakpoint && width < desktopBreakpoint;
  static bool isDesktop(double width) => width >= desktopBreakpoint;
}
