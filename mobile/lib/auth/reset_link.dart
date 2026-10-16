/// Only the existing reset capability URL is accepted. Never log incoming links.
String? resetLinkToken(String? value) {
  if (value == null) return null;
  final uri = Uri.tryParse(value);
  if (uri == null ||
      uri.scheme != 'https' ||
      uri.host != 'api.qinndy.com' ||
      uri.port != 443 ||
      uri.userInfo.isNotEmpty ||
      uri.hasQuery ||
      uri.path != '/auth/email/reset' ||
      !RegExp(r'^[A-Za-z0-9_-]{43}$').hasMatch(uri.fragment)) {
    return null;
  }
  return uri.fragment;
}
