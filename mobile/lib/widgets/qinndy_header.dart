import 'package:flutter/material.dart';

import 'home_dashboard.dart';
import 'qinndy_logo.dart';

const qinndyPageGradient = LinearGradient(
  begin: Alignment.topLeft,
  end: Alignment.bottomRight,
  colors: [Color(0xFFEAF6E9), Color(0xFFF7FAF7), Color(0xFFF7FAF7)],
);

class QinndyHeader extends StatelessWidget {
  final String? name;
  final VoidCallback onNotifications;
  final VoidCallback onProfile;
  const QinndyHeader({
    super.key,
    this.name,
    required this.onNotifications,
    required this.onProfile,
  });
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 8),
    child: Row(
      children: [
        const Expanded(
          child: Align(
            alignment: Alignment.centerLeft,
            child: QinndyLogo(width: 140, height: 38),
          ),
        ),
        IconButton(
          tooltip: 'Уведомления',
          onPressed: onNotifications,
          icon: const Icon(Icons.notifications_none, color: homeMuted),
        ),
        InkWell(
          onTap: onProfile,
          borderRadius: BorderRadius.circular(24),
          child: CircleAvatar(
            radius: 19,
            backgroundColor: const Color(0xFF67B975),
            child: Text(
              (name?.isNotEmpty ?? false)
                  ? name!.characters.first.toUpperCase()
                  : 'Я',
              style: const TextStyle(color: Colors.white),
            ),
          ),
        ),
      ],
    ),
  );
}
