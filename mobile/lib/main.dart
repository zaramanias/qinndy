import 'package:flutter/material.dart';

import 'api/api_client.dart';
import 'config/api_config.dart';
import 'screens/login_screen.dart';
import 'auth/token_store.dart';
import 'auth/reset_link.dart';
import 'screens/password_reset_screen.dart';

void main() => runApp(const DocAgentApp());

class DocAgentApp extends StatefulWidget {
  final ApiClient? client;
  final TokenStore tokenStore;
  const DocAgentApp({
    super.key,
    this.client,
    this.tokenStore = const SecureTokenStore(),
  });
  @override
  State<DocAgentApp> createState() => _DocAgentAppState();
}

class _DocAgentAppState extends State<DocAgentApp> with WidgetsBindingObserver {
  late final _client = widget.client ?? ApiClient(config: const ApiConfig());
  final _navigator = GlobalKey<NavigatorState>();
  @override
  void initState() {
    super.initState();
    // Observe before MaterialApp: its Navigator adapter strips the origin.
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  Future<bool> didPushRouteInformation(RouteInformation information) async {
    final value = information.uri.toString();
    if (resetLinkToken(value) != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) {
          _navigator.currentState?.pushAndRemoveUntil(
            _route(value),
            (_) => false,
          );
        }
      });
      WidgetsBinding.instance.scheduleFrame();
    }
    // Consume invalid links too, without passing secrets to named-route diagnostics.
    return true;
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    if (widget.client == null) _client.close();
    super.dispose();
  }

  Route<void> _route(String? name) {
    final token = resetLinkToken(name);
    return MaterialPageRoute<void>(
      // Never retain the incoming URL/token in route settings or diagnostics.
      settings: RouteSettings(name: token == null ? '/' : '/reset-password'),
      builder: (_) => token == null
          ? LoginScreen(client: _client, tokenStore: widget.tokenStore)
          : PasswordResetScreen(
              client: _client,
              linkToken: token,
              onLinkComplete: () async {
                await widget.tokenStore.deleteToken();
                if (!mounted) return;
                _navigator.currentState!.pushAndRemoveUntil(
                  _route('/'),
                  (_) => false,
                );
              },
            ),
    );
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Qinndy',
    navigatorKey: _navigator,
    onGenerateInitialRoutes: (name) => [_route(name)],
    onGenerateRoute: (settings) => _route(settings.name),
  );
}
