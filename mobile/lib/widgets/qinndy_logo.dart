import 'package:flutter/material.dart';

class QinndyLogo extends StatelessWidget {
  final double width;
  final double height;
  const QinndyLogo({super.key, this.width = 216, this.height = 72});
  @override
  Widget build(BuildContext context) => Image.asset(
    'assets/brand/qinndy-logo-primary.png',
    width: width,
    height: height,
    fit: BoxFit.contain,
    semanticLabel: 'Qinndy',
  );
}
