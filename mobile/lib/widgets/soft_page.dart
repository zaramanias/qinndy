import 'package:flutter/material.dart';

import 'home_dashboard.dart';
import 'qinndy_logo.dart';
import 'form_style.dart';

class SoftPageBody extends StatelessWidget {
  final bool authBranding;
  final String? asset;
  final double contentGap;
  final bool spaceFields;
  final bool showPanel;
  final Widget child;
  final IconData icon;
  final String description;
  const SoftPageBody({
    super.key,
    this.asset,
    this.authBranding = false,
    this.contentGap = 24,
    this.spaceFields = false,
    this.showPanel = true,
    required this.child,
    required this.icon,
    required this.description,
  });
  @override
  Widget build(BuildContext context) => DecoratedBox(
    decoration: const BoxDecoration(color: Color(0xFFF7FAF7)),
    child: SingleChildScrollView(
      padding: const EdgeInsets.all(20),
      child: Column(
        children: [
          const SizedBox(height: 16),
          if (authBranding)
            const QinndyLogo()
          else
            CircleAvatar(
              radius: asset == null ? 36 : 56,
              backgroundColor: const Color(0xFFD4F0DF),
              child: asset == null
                  ? Icon(icon, size: 36, color: homeGreen)
                  : Padding(
                      padding: const EdgeInsets.all(14),
                      child: Image.asset(
                        asset!,
                        width: 84,
                        height: 84,
                        fit: BoxFit.contain,
                      ),
                    ),
            ),
          const SizedBox(height: 16),
          Text(
            description,
            textAlign: TextAlign.center,
            style: const TextStyle(fontSize: 16, color: homeMuted),
          ),
          SizedBox(height: contentGap),
          Builder(
            builder: (context) {
              final content = Theme(
                data: docAgentFormTheme(context),
                child: spaceFields && child is Column
                    ? Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          for (final item in (child as Column).children)
                            Padding(
                              padding: const EdgeInsets.only(bottom: 14),
                              child: item,
                            ),
                        ],
                      )
                    : child,
              );
              return showPanel ? HomePanel(child: content) : content;
            },
          ),
        ],
      ),
    ),
  );
}
