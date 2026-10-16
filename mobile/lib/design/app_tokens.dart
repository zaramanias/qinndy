import 'package:flutter/painting.dart';

/// Shared defaults for future layouts; existing screens are unchanged.
abstract final class AppTokens {
  static const primaryGreen = Color(0xFF3FAE68);
  static const appBackground = Color(0xFFF7FAF7);
  static const surface = Color(0xFFFFFFFF);
  static const primaryText = Color(0xFF1C2A21);
  static const secondaryText = Color(0xFF738078);

  static const double cardRadius = 22;
  static const double fieldRadius = 14;

  static const double spacing8 = 8;
  static const double spacing12 = 12;
  static const double spacing16 = 16;
  static const double spacing24 = 24;
  static const double spacing32 = 32;

  static const double desktopMaxWidth = 1200;
}
