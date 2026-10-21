import '../account/currencies.dart';

import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import '../receipts/receipt_models.dart';
import '../receipts/mobile_ocr.dart';

import 'package:http/http.dart' as http;

import '../config/api_config.dart';
import '../assistant/assistant_response.dart';
import '../assistant/expense_assistant_response.dart';
import '../assistant/conversation_history.dart';

class ApiClient {
  final ApiConfig config;
  final http.Client _http;
  final Duration timeout;
  final Duration assistantTimeout;

  ApiClient({
    required this.config,
    http.Client? client,
    this.timeout = const Duration(seconds: 10),
    this.assistantTimeout = const Duration(seconds: 55),
  }) : _http = client ?? http.Client();

  Future<List<PreparedReceipt>> getPendingReceipts(String token) async {
    final data = await _requestJson('receipts/pending', token: token);
    if (data is! List) throw const ResponseException();
    return data.map(PreparedReceipt.fromJson).toList();
  }

  Future<ExpenseReceiptImage> getExpenseReceipt(
    String token,
    int expenseId,
  ) async {
    final uri = config.endpoint('expenses/$expenseId/receipt');
    try {
      final response = await _http
          .get(uri, headers: {'Authorization': 'Bearer $token'})
          .timeout(timeout);
      if (response.statusCode == 401) throw const AuthException();
      if (response.statusCode == 404) {
        throw const ReceiptImageNotFoundException();
      }
      if (response.statusCode >= 500) throw const ServerException();
      final contentType = response.headers['content-type']
          ?.split(';')
          .first
          .trim()
          .toLowerCase();
      if (response.statusCode != 200 ||
          response.bodyBytes.isEmpty ||
          !['image/jpeg', 'image/png', 'image/webp'].contains(contentType)) {
        throw const ResponseException();
      }
      return ExpenseReceiptImage(response.bodyBytes, contentType!);
    } on TimeoutException {
      throw const NetworkException();
    } on ApiException {
      rethrow;
    } catch (_) {
      throw const NetworkException();
    }
  }

  Future<AssistantResponse> askProduct(String token, String message) async {
    final text = message.trim();
    if (text.isEmpty || utf8.encode(text).length > 4096) {
      throw const ValidationException();
    }
    final data = await _requestJson(
      'assistant/product',
      token: token,
      post: true,
      body: {'message': text},
      requestTimeout: assistantTimeout,
    );
    try {
      return AssistantResponse.fromJson(data);
    } on FormatException {
      throw const ResponseException();
    }
  }

  Future<ExpenseAssistantResponse> askExpenses(
    String token,
    String message, {
    List<ConversationTurn> history = const [],
  }) async {
    final text = message.trim();
    if (text.isEmpty || utf8.encode(text).length > 4096) {
      throw const ValidationException();
    }
    final data = await _requestJson(
      'assistant/expenses',
      token: token,
      post: true,
      body: {
        'message': text,
        if (history.isNotEmpty)
          'history': boundedHistory(history)
              .map((turn) => turn.toJson())
              .toList(),
      },
      requestTimeout: assistantTimeout,
    );
    try {
      return ExpenseAssistantResponse.fromJson(data);
    } on FormatException {
      throw const ResponseException();
    }
  }

  Future<dynamic> _requestJson(
    String path, {
    String? token,
    Map<String, dynamic>? body,
    bool post = false,
    bool patch = false,
    bool put = false,
    bool delete = false,
    int successStatus = 200,
    Duration? requestTimeout,
  }) async {
    final uri = config.endpoint(path);
    try {
      final headers = <String, String>{
        if (post || patch || put) 'Content-Type': 'application/json',
        if (token != null) 'Authorization': 'Bearer $token',
      };
      final response =
          await (delete
                  ? _http.delete(uri, headers: headers)
                  : put
                  ? _http.put(uri, headers: headers, body: jsonEncode(body))
                  : patch
                  ? _http.patch(uri, headers: headers, body: jsonEncode(body))
                  : post
                  ? _http.post(
                      uri,
                      headers: headers,
                      body: body == null ? null : jsonEncode(body),
                    )
                  : _http.get(uri, headers: headers))
              .timeout(requestTimeout ?? timeout);
      if (path.startsWith('auth/register/')) {
        if (response.statusCode == 409) {
          throw const RegistrationEmailExistsException();
        }
        if (response.statusCode == 400) throw const RegistrationCodeException();
        if (response.statusCode == 503) {
          throw const RegistrationDeliveryException();
        }
      }
      if (path == 'auth/email/reset' && response.statusCode == 400) {
        throw const ApiException(
          'Ссылка уже использована или срок её действия истёк. Запросите новую',
        );
      }
      if (path.startsWith('auth/password-reset/') &&
          response.statusCode == 400) {
        throw const PasswordResetCodeException();
      }
      if (path == 'expenses' && post && response.statusCode == 409) {
        throw const DuplicateExpenseException();
      }
      if ((patch || delete) && response.statusCode == 404) {
        throw const ExpenseNotFoundException();
      }
      if (path == 'account/currency' && response.statusCode == 409) {
        throw const ApiException(
          'Валюту нельзя изменить после добавления расходов.',
        );
      }
      if (path == 'auth/account' && response.statusCode == 409) {
        throw const ApiException(
          'Дождитесь завершения обработки чека или письма и повторите удаление.',
        );
      }
      if ((patch || delete) && response.statusCode == 409) {
        throw const ExpenseConflictException();
      }
      if (path.startsWith('receipts/pending/') && path.endsWith('/confirm')) {
        if (response.statusCode == 404) {
          throw const PendingReceiptNotFoundException();
        }
        if (response.statusCode == 409) {
          throw const ReceiptConfirmationConflictException();
        }
      }
      if (response.statusCode == 401) throw const AuthException();
      if (response.statusCode == 403) {
        dynamic errorBody;
        try {
          errorBody = jsonDecode(response.body);
        } on FormatException {
          // An unrecognized 403 retains the generic safe HTTP error below.
        }
        if (errorBody is Map<String, dynamic> &&
            errorBody['detail'] is Map<String, dynamic> &&
            errorBody['detail']['code'] == 'CURRENCY_SELECTION_REQUIRED') {
          throw const CurrencySelectionRequiredException();
        }
      }
      if ((path == 'assistant/product' || path == 'assistant/expenses') &&
          response.statusCode == 413) {
        throw const ValidationException();
      }
      if (response.statusCode == 422) throw const ValidationException();
      if (response.statusCode == 429) throw const RateLimitException();
      if (response.statusCode >= 500) throw const ServerException();
      if (response.statusCode != successStatus) {
        throw ApiException('Сервер вернул HTTP ${response.statusCode}.');
      }
      if (path == 'assistant/product' && response.bodyBytes.length > 73728) {
        throw const ResponseException();
      }
      if (path == 'assistant/expenses' && response.bodyBytes.length > 98304) {
        throw const ResponseException();
      }
      final data = jsonDecode(response.body);
      return data;
    } on TimeoutException {
      if (path == 'assistant/product' || path == 'assistant/expenses') {
        throw const AssistantTimeoutException();
      }
      throw const NetworkException();
    } on FormatException {
      throw const ResponseException();
    } on ApiException {
      rethrow;
    } catch (_) {
      throw const NetworkException();
    }
  }

  Future<Map<String, dynamic>> _request(
    String path, {
    String? token,
    Map<String, dynamic>? body,
    bool post = false,
  }) async {
    final data = await _requestJson(path, token: token, body: body, post: post);
    if (data is! Map<String, dynamic>) throw const ResponseException();
    return data;
  }

  Future<ConfirmedReceiptResult> confirmPendingReceipt(
    String token,
    String pendingReceiptId,
    String merchant,
    String category,
    double total,
    String date, {
    bool confirmDuplicate = false,
  }) async {
    return ConfirmedReceiptResult.fromJson(
      await _requestJson(
        'receipts/pending/${Uri.encodeComponent(pendingReceiptId)}/confirm',
        token: token,
        post: true,
        body: {
          'merchant': merchant,
          'category': category,
          'total': total,
          'date': date,
          if (confirmDuplicate) 'confirm_duplicate': true,
        },
      ),
    );
  }

  Future<PreparedReceipt> prepareReceipt(
    String token,
    Uint8List jpegBytes,
    String filename, {
    MobileOcrResult? ocr,
  }) async {
    final uri = config.endpoint(
      ocr == null ? 'receipts/prepare' : 'receipts/prepare-ocr',
    );
    if (!RegExp(r'^[a-zA-Z0-9_-]+\.jpg$').hasMatch(filename) ||
        jpegBytes.length < 3 ||
        jpegBytes[0] != 255 ||
        jpegBytes[1] != 216 ||
        jpegBytes[2] != 255) {
      throw const ReceiptUploadException(415);
    }
    final request = http.MultipartRequest('POST', uri)
      ..headers['Authorization'] = 'Bearer $token'
      ..files.add(
        http.MultipartFile.fromBytes(
          'file',
          jpegBytes,
          filename: filename,
          contentType: http.MediaType('image', 'jpeg'),
        ),
      );
    if (ocr != null) request.fields['ocr'] = ocr.encode();
    try {
      final response = await (() async {
        return http.Response.fromStream(await _http.send(request));
      })().timeout(timeout);
      if (response.statusCode == 401) throw const AuthException();
      if ([400, 409, 413, 415, 422].contains(response.statusCode)) {
        throw ReceiptUploadException(response.statusCode);
      }
      if (response.statusCode >= 500) throw const ServerException();
      if (response.statusCode != 201) throw const ResponseException();
      return PreparedReceipt.fromJson(jsonDecode(response.body));
    } on TimeoutException {
      throw const NetworkException();
    } on FormatException {
      throw const ResponseException();
    } on ApiException {
      rethrow;
    } catch (_) {
      throw const NetworkException();
    }
  }

  Future<void> cancelPendingReceipt(
    String token,
    String pendingReceiptId,
  ) async {
    try {
      final data = await _requestJson(
        'receipts/pending/${Uri.encodeComponent(pendingReceiptId)}',
        token: token,
        delete: true,
      );
      if (data is! Map<String, dynamic> || data['status'] != 'ok') {
        throw const ResponseException();
      }
    } on ExpenseNotFoundException {
      // DELETE 404 means there is no remaining pending receipt to cancel.
      return;
    }
  }

  Future<DeleteExpenseResult> deleteExpense(String token, int expenseId) async {
    return DeleteExpenseResult.fromJson(
      await _requestJson('expenses/$expenseId', token: token, delete: true),
    );
  }

  Future<Expense> updateExpense(
    String token,
    int expenseId, {
    String? merchant,
    String? category,
    double? total,
    String? date,
  }) async {
    return Expense.fromJson(
      await _requestJson(
        'expenses/$expenseId',
        token: token,
        patch: true,
        body: {
          'merchant': ?merchant,
          'category': ?category,
          'total': ?total,
          'date': ?date,
        },
      ),
    );
  }

  Future<Expense> createExpense(
    String token,
    String merchant,
    String category,
    double total,
    String date, {
    bool confirmDuplicate = false,
  }) async {
    final data = await _requestJson(
      'expenses',
      token: token,
      post: true,
      successStatus: 201,
      body: {
        'merchant': merchant,
        'category': category,
        'total': total,
        'date': date,
        'confirm_duplicate': confirmDuplicate,
      },
    );
    return Expense.fromJson(data);
  }

  Future<List<Expense>> getExpenses(String token) async {
    final data = await _requestJson('expenses', token: token);
    if (data is! List) throw const ResponseException();
    return data.map(Expense.fromJson).toList();
  }

  Future<List<CategoryInfo>> getCategories() async {
    final data = await _requestJson('categories');
    if (data is! List) throw const ResponseException();
    return data.map(CategoryInfo.fromJson).toList();
  }

  Future<void> health() async {
    if ((await _request('health'))['status'] != 'ok') {
      throw const ResponseException();
    }
  }

  Future<String> login(String email, String password) async {
    final data = await _request(
      'auth/login',
      post: true,
      body: {'email': email, 'password': password},
    );
    final token = data['access_token'];
    if (token is! String ||
        token.isEmpty ||
        data['token_type'] != 'bearer' ||
        data['expires_in'] is! int) {
      throw const ResponseException();
    }
    return token;
  }

  Future<CurrentUser> getMe(String token) async {
    return CurrentUser.fromJson(await _request('auth/me', token: token));
  }

  Future<CurrentUser> setAccountCurrency(String token, String currency) async {
    return CurrentUser.fromJson(
      await _requestJson(
        'account/currency',
        token: token,
        put: true,
        body: {'currency': currency},
      ),
    );
  }

  Future<bool> deleteAccount(String token) async {
    final data = await _requestJson('auth/account', token: token, delete: true);
    if (data is! Map<String, dynamic> ||
        data['status'] != 'ok' ||
        data['account_deleted'] != true ||
        data['cleanup_pending'] is! bool) {
      throw const ResponseException();
    }
    return data['cleanup_pending'] as bool;
  }

  Future<void> logout(String token) async {
    if ((await _request('auth/logout', token: token, post: true))['status'] !=
        'ok') {
      throw const ResponseException();
    }
  }

  Future<RegistrationChallenge> startRegistration(String email) async {
    final data = await _request(
      'auth/register/start',
      post: true,
      body: {'email': email},
    );
    if (data['challenge_id'] is! String ||
        (data['challenge_id'] as String).isEmpty ||
        data['expires_in'] is! int ||
        (data['expires_in'] as int) <= 0 ||
        data['resend_after'] is! int ||
        (data['resend_after'] as int) < 0) {
      throw const ResponseException();
    }
    return RegistrationChallenge(
      data['challenge_id'] as String,
      data['expires_in'] as int,
      data['resend_after'] as int,
    );
  }

  Future<void> verifyRegistration(
    String challengeId,
    String code,
    String name,
    String password,
  ) async {
    final data = await _request(
      'auth/register/verify',
      post: true,
      body: {
        'challenge_id': challengeId,
        'code': code,
        'name': name,
        'password': password,
      },
    );
    if (data['status'] != 'ok') throw const ResponseException();
  }

  Future<void> resetPasswordFromLink(String linkToken, String password) async {
    final origin = config.endpoint('auth/email/reset');
    // Never send a capability to a development or differently configured server.
    if (origin.scheme != 'https' ||
        origin.host != 'api.qinndy.com' ||
        origin.port != 443 ||
        origin.path != '/auth/email/reset') {
      throw const ApiConfigurationException(
        'Для ссылки восстановления нужен API https://api.qinndy.com.',
      );
    }
    final data = await _requestJson(
      'auth/email/reset',
      post: true,
      body: {'token': linkToken, 'password': password},
    );
    if (data is! Map || data['status'] != 'ok') throw const ResponseException();
  }

  Future<PasswordResetChallenge> startPasswordReset(String email) async {
    final data = await _request(
      'auth/password-reset/start',
      post: true,
      body: {'email': email},
    );
    if (data['challenge_id'] is! String ||
        (data['challenge_id'] as String).isEmpty ||
        data['expires_in'] is! int ||
        (data['expires_in'] as int) <= 0) {
      throw const ResponseException();
    }
    return PasswordResetChallenge(
      data['challenge_id'] as String,
      data['expires_in'] as int,
    );
  }

  Future<void> verifyPasswordReset(
    String challengeId,
    String code,
    String newPassword,
  ) async {
    final data = await _request(
      'auth/password-reset/verify',
      post: true,
      body: {
        'challenge_id': challengeId,
        'code': code,
        'new_password': newPassword,
      },
    );
    if (data['status'] != 'ok') {
      throw const ResponseException();
    }
  }

  void close() => _http.close();
}

class ApiException implements Exception {
  final String message;
  const ApiException(this.message);
}

class CurrentUser {
  final int id;
  final String email;
  final String? name;
  final String? primaryCurrency;
  final bool currencySelectionRequired;
  final bool currencyChangeAllowed;
  const CurrentUser(
    this.id,
    this.email,
    this.name, {
    this.primaryCurrency,
    this.currencySelectionRequired = true,
    this.currencyChangeAllowed = false,
  });
  bool get needsCurrencySelection =>
      currencySelectionRequired || primaryCurrency == null;

  factory CurrentUser.fromJson(dynamic data) {
    if (data is! Map<String, dynamic> ||
        data['id'] is! int ||
        data['email'] is! String ||
        (data['name'] != null && data['name'] is! String) ||
        (data['primary_currency'] != null &&
            (data['primary_currency'] is! String ||
                !currencyNames.containsKey(data['primary_currency']))) ||
        (data.containsKey('currency_selection_required') &&
            data['currency_selection_required'] is! bool) ||
        (data.containsKey('currency_change_allowed') &&
            data['currency_change_allowed'] is! bool)) {
      throw const ResponseException();
    }
    final currency = data['primary_currency'] as String?;
    return CurrentUser(
      data['id'] as int,
      data['email'] as String,
      data['name'] as String?,
      primaryCurrency: currency,
      currencySelectionRequired:
          data['currency_selection_required'] as bool? ?? (currency == null),
      currencyChangeAllowed: data['currency_change_allowed'] as bool? ?? false,
    );
  }
}

class CurrencySelectionRequiredException extends ApiException {
  const CurrencySelectionRequiredException()
    : super('Выберите основную валюту и повторите действие.');
}

class AuthException extends ApiException {
  const AuthException()
    : super('Неверный email или пароль либо сессия истекла.');
}

class ValidationException extends ApiException {
  const ValidationException() : super('Проверьте введённые данные.');
}

class RateLimitException extends ApiException {
  const RateLimitException()
    : super('Слишком много попыток. Попробуйте позже.');
}

class ServerException extends ApiException {
  const ServerException() : super('Ошибка сервера. Попробуйте снова.');
}

class NetworkException extends ApiException {
  const NetworkException()
    : super('Не удалось связаться с сервером. Проверьте подключение.');
}

class ResponseException extends ApiException {
  const ResponseException() : super('Некорректный ответ сервера.');
}

class RegistrationChallenge {
  final String challengeId;
  final int expiresIn;
  final int resendAfter;
  const RegistrationChallenge(
    this.challengeId,
    this.expiresIn,
    this.resendAfter,
  );
}

class RegistrationEmailExistsException extends ApiException {
  const RegistrationEmailExistsException()
    : super('Email уже зарегистрирован. Войдите в аккаунт.');
}

class RegistrationCodeException extends ApiException {
  const RegistrationCodeException()
    : super('Код неверен или истёк. Проверьте код или запросите новый.');
}

class RegistrationDeliveryException extends ApiException {
  const RegistrationDeliveryException()
    : super('Не удалось отправить письмо. Попробуйте позже.');
}

class PasswordResetChallenge {
  final String challengeId;
  final int expiresIn;
  const PasswordResetChallenge(this.challengeId, this.expiresIn);
}

class PasswordResetCodeException extends ApiException {
  const PasswordResetCodeException()
    : super('Код неверен или срок восстановления истёк.');
}

class Expense {
  final int id;
  final String date, merchant, category, filename;
  final double total;
  final String? currency;
  const Expense(
    this.id,
    this.date,
    this.merchant,
    this.category,
    this.total,
    this.filename, {
    this.currency,
  });
  factory Expense.fromJson(dynamic data) {
    if (data is! Map<String, dynamic> ||
        data['id'] is! int ||
        data['date'] is! String ||
        data['merchant'] is! String ||
        data['category'] is! String ||
        data['filename'] is! String ||
        (data['currency'] != null && data['currency'] is! String) ||
        data['total'] is! num ||
        !(data['total'] as num).isFinite) {
      throw const ResponseException();
    }
    return Expense(
      data['id'] as int,
      data['date'] as String,
      data['merchant'] as String,
      data['category'] as String,
      (data['total'] as num).toDouble(),
      data['filename'] as String,
      currency: data['currency'] as String?,
    );
  }
}

class CategoryInfo {
  final String id;
  final Map<String, String> labels;
  const CategoryInfo(this.id, this.labels);
  factory CategoryInfo.fromJson(dynamic data) {
    if (data is! Map<String, dynamic> ||
        data['id'] is! String ||
        data['labels'] is! Map<String, dynamic>) {
      throw const ResponseException();
    }
    final labels = data['labels'] as Map<String, dynamic>;
    if (labels.values.any((value) => value is! String)) {
      throw const ResponseException();
    }
    return CategoryInfo(data['id'] as String, labels.cast<String, String>());
  }
}

class DuplicateExpenseException extends ApiException {
  const DuplicateExpenseException() : super('Похожий расход уже существует.');
}

class ExpenseNotFoundException extends ApiException {
  const ExpenseNotFoundException()
    : super('Расход больше недоступен. Вернитесь к списку.');
}

class ExpenseConflictException extends ApiException {
  const ExpenseConflictException()
    : super('Расход изменился. Обновите список и попробуйте снова.');
}

class DeleteExpenseResult {
  final String status;
  final bool expenseDeleted;
  final bool? fileDeleted;
  const DeleteExpenseResult(this.status, this.expenseDeleted, this.fileDeleted);
  factory DeleteExpenseResult.fromJson(dynamic data) {
    if (data is! Map<String, dynamic> ||
        data['expense_deleted'] != true ||
        !data.containsKey('file_deleted') ||
        (data['file_deleted'] != null && data['file_deleted'] is! bool) ||
        (data['status'] != 'ok' && data['status'] != 'partial') ||
        (data['status'] == 'partial' && data['file_deleted'] != false)) {
      throw const ResponseException();
    }
    return DeleteExpenseResult(data['status'], true, data['file_deleted']);
  }
}

class ReceiptUploadException extends ApiException {
  final int statusCode;
  const ReceiptUploadException(this.statusCode)
    : super(
        statusCode == 409
            ? 'Этот файл чека уже был загружен.'
            : statusCode == 413
            ? 'Файл слишком большой.'
            : statusCode == 415
            ? 'Формат изображения не поддерживается.'
            : statusCode == 422
            ? 'Не удалось распознать чек.'
            : 'Не удалось отправить изображение чека.',
      );
}

class PendingReceiptNotFoundException extends ApiException {
  const PendingReceiptNotFoundException()
    : super('Этот чек больше недоступен.');
}

class ReceiptConfirmationConflictException extends ApiException {
  const ReceiptConfirmationConflictException()
    : super('Не удалось подтвердить чек. Обновите данные и попробуйте снова.');
}

class ExpenseReceiptImage {
  final Uint8List bytes;
  final String contentType;
  const ExpenseReceiptImage(this.bytes, this.contentType);
}

class ReceiptImageNotFoundException extends ApiException {
  const ReceiptImageNotFoundException() : super('Изображение чека недоступно.');
}

class AssistantTimeoutException extends ApiException {
  const AssistantTimeoutException()
    : super('Ответ занимает слишком много времени. Попробуйте позже.');
}
