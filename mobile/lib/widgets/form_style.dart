import 'package:flutter/material.dart';

import 'home_dashboard.dart';

const formBackground = Color(0xFFF7FAF7);
OutlineInputBorder formBorder([Color color = const Color(0xFFE2EEE4)]) =>
    OutlineInputBorder(
      borderRadius: BorderRadius.circular(14),
      borderSide: BorderSide(color: color),
    );

ThemeData docAgentFormTheme(BuildContext context) => Theme.of(context).copyWith(
  colorScheme: ColorScheme.fromSeed(
    seedColor: homeGreen,
    primary: homeGreen,
    surface: formBackground,
    onSurface: homeInk,
  ),
  scaffoldBackgroundColor: formBackground,
  appBarTheme: const AppBarTheme(
    backgroundColor: formBackground,
    surfaceTintColor: Colors.transparent,
    foregroundColor: homeInk,
  ),
  inputDecorationTheme: InputDecorationTheme(
    filled: true,
    fillColor: formBackground,
    contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 16),
    border: formBorder(),
    enabledBorder: formBorder(),
    focusedBorder: formBorder(homeGreen),
  ),
  elevatedButtonTheme: ElevatedButtonThemeData(
    style: ElevatedButton.styleFrom(
      backgroundColor: homeGreen,
      foregroundColor: Colors.white,
      minimumSize: const Size(double.infinity, 48),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
    ),
  ),
  textButtonTheme: TextButtonThemeData(
    style: TextButton.styleFrom(foregroundColor: homeGreen),
  ),
  datePickerTheme: const DatePickerThemeData(
    backgroundColor: formBackground,
    surfaceTintColor: Colors.transparent,
  ),
);

Widget docAgentDatePicker(BuildContext context, Widget? child) =>
    Theme(data: docAgentFormTheme(context), child: child!);

/// Shared editable email input for all authentication forms.
class AuthEmailField extends StatelessWidget {
  final TextEditingController controller;
  final bool enabled;
  const AuthEmailField({
    super.key,
    required this.controller,
    this.enabled = true,
  });

  @override
  Widget build(BuildContext context) => TextField(
    controller: controller,
    enabled: enabled,
    readOnly: false,
    canRequestFocus: true,
    keyboardType: TextInputType.emailAddress,
    textInputAction: TextInputAction.next,
    autocorrect: false,
    enableSuggestions: false,
    textCapitalization: TextCapitalization.none,
    decoration: const InputDecoration(labelText: 'Email'),
  );
}

class FormDateControl extends StatelessWidget {
  final String text;
  final VoidCallback? onPressed;
  const FormDateControl({
    super.key,
    required this.text,
    required this.onPressed,
  });
  @override
  Widget build(BuildContext context) => SizedBox(
    width: double.infinity,
    child: OutlinedButton(
      style: OutlinedButton.styleFrom(
        backgroundColor: formBackground,
        foregroundColor: homeInk,
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 16),
        side: const BorderSide(color: Color(0xFFE2EEE4)),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      ),
      onPressed: onPressed,
      child: Row(
        mainAxisAlignment: MainAxisAlignment.start,
        children: [
          const Icon(Icons.calendar_month_outlined),
          const SizedBox(width: 8),
          Flexible(child: Text(text)),
        ],
      ),
    ),
  );
}
