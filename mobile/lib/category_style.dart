import 'package:flutter/material.dart';

class CategoryStyle {
  final IconData icon;
  final Color color;
  final Color background;
  const CategoryStyle(this.icon, this.color, this.background);
}

// Presentation metadata only; IDs and labels remain backend-owned.
const categoryStyles = <String, CategoryStyle>{
  'groceries': CategoryStyle(
    Icons.shopping_basket_rounded,
    Color(0xFF63A86B),
    Color(0xFFE8F4E9),
  ),
  'restaurants': CategoryStyle(
    Icons.restaurant_rounded,
    Color(0xFFE58A4A),
    Color(0xFFFCEEDF),
  ),
  'beauty': CategoryStyle(
    Icons.spa_rounded,
    Color(0xFFD67CA5),
    Color(0xFFF9E8F0),
  ),
  'sports': CategoryStyle(
    Icons.fitness_center_rounded,
    Color(0xFF4FA8A8),
    Color(0xFFE3F3F3),
  ),
  'books': CategoryStyle(
    Icons.menu_book_rounded,
    Color(0xFF8D73B8),
    Color(0xFFEEE9F6),
  ),
  'home': CategoryStyle(
    Icons.chair_rounded,
    Color(0xFFB78A5A),
    Color(0xFFF4ECE4),
  ),
  'clothing': CategoryStyle(
    Icons.checkroom_rounded,
    Color(0xFFC06E8C),
    Color(0xFFF7E7ED),
  ),
  'transport': CategoryStyle(
    Icons.directions_car_rounded,
    Color(0xFF527FA8),
    Color(0xFFE5EEF6),
  ),
  'housing': CategoryStyle(
    Icons.home_rounded,
    Color(0xFF7A8D68),
    Color(0xFFEBF0E7),
  ),
  'subscriptions': CategoryStyle(
    Icons.subscriptions_rounded,
    Color(0xFF6876B8),
    Color(0xFFE9EBF7),
  ),
  'travel': CategoryStyle(
    Icons.flight_rounded,
    Color(0xFF4294B8),
    Color(0xFFE3F1F7),
  ),
  'education': CategoryStyle(
    Icons.school_rounded,
    Color(0xFF9B78C2),
    Color(0xFFF0EAF7),
  ),
  'school': CategoryStyle(
    Icons.backpack_rounded,
    Color(0xFFD4A03C),
    Color(0xFFF9F0DA),
  ),
  'child': CategoryStyle(
    Icons.child_care_rounded,
    Color(0xFFE39A72),
    Color(0xFFFAECE4),
  ),
  'gifts': CategoryStyle(
    Icons.card_giftcard_rounded,
    Color(0xFFD96875),
    Color(0xFFF9E5E7),
  ),
  'work': CategoryStyle(
    Icons.work_rounded,
    Color(0xFF657A8B),
    Color(0xFFE9EEF1),
  ),
  'health': CategoryStyle(
    Icons.health_and_safety_rounded,
    Color(0xFFD85C61),
    Color(0xFFF9E3E4),
  ),
  'pets': CategoryStyle(
    Icons.pets_rounded,
    Color(0xFFA67950),
    Color(0xFFF2EAE3),
  ),
  'electronics': CategoryStyle(
    Icons.devices_rounded,
    Color(0xFF4E73A8),
    Color(0xFFE6ECF5),
  ),
  'other': CategoryStyle(
    Icons.more_horiz_rounded,
    Color(0xFF8A8F94),
    Color(0xFFECEEEF),
  ),
};
CategoryStyle categoryStyle(String id) =>
    categoryStyles[id] ?? categoryStyles['other']!;

class CategoryBadge extends StatelessWidget {
  final String category;
  final double size;
  const CategoryBadge(this.category, {super.key, this.size = 20});
  @override
  Widget build(BuildContext context) {
    final style = categoryStyle(category);
    return Container(
      padding: const EdgeInsets.all(8),
      decoration: BoxDecoration(
        color: style.background,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Icon(style.icon, color: style.color, size: size),
    );
  }
}

class CategoryOption extends StatelessWidget {
  final String id;
  final String label;
  const CategoryOption(this.id, this.label, {super.key});
  @override
  Widget build(BuildContext context) => Row(
    children: [
      CategoryBadge(id, size: 18),
      const SizedBox(width: 8),
      Expanded(
        child: Text(label, maxLines: 1, overflow: TextOverflow.ellipsis),
      ),
    ],
  );
}
