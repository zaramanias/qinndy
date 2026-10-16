import 'package:docagent_mobile/design/responsive.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  for (final (width, mobile, tablet, desktop) in [
    (699.0, true, false, false),
    (700.0, false, true, false),
    (1099.0, false, true, false),
    (1100.0, false, false, true),
  ]) {
    test('breakpoint at $width logical pixels', () {
      expect(Responsive.isMobile(width), mobile);
      expect(Responsive.isTablet(width), tablet);
      expect(Responsive.isDesktop(width), desktop);
    });
  }
}
