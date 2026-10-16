# DocAgent mobile

Минимальный Flutter client: health, login, восстановление сессии и logout. Backend запускается отдельно.
API_BASE_URL обязателен; fallback URL отсутствует. Bearer хранится через flutter_secure_storage (Keychain/защищённое хранилище Android).

```sh
# iOS simulator
flutter run --dart-define=API_BASE_URL=http://127.0.0.1:8000
# Android emulator
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000
```

Для физического устройства задайте доступный ему LAN/HTTPS URL.
HTTP разрешён только в debug-сборках; для release используйте HTTPS.
Для запуска нужны настроенные Xcode/iOS simulator или Android SDK/emulator.
Стандартные com.example identifiers временные, не предназначены для публикации.

```sh
flutter analyze
flutter test --dart-define=API_BASE_URL=https://config.example.test test/api_client_test.dart test/widget_test.dart
```
