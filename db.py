import sqlite3
from categories import normalize_category, migrate_category_columns
import os
import re
import time
import secrets
import bcrypt
import pandas as pd
import math
from datetime import date, datetime, timezone
from pathlib import Path
from contextlib import closing

from runtime_paths import database_path

DB_PATH = str(database_path())

def get_connection():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.row_factory = sqlite3.Row
    return conn


_PENDING_SCHEMA = """CREATE TABLE IF NOT EXISTS {table} (
        id TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL,
        filename TEXT NOT NULL,
        relative_path TEXT NOT NULL,
        file_hash TEXT NOT NULL,
        prediction_json TEXT NOT NULL,
        analysis_json TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'pending'
            CHECK(state IN ('pending', 'confirming', 'cancelling', 'confirmed')),
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        result_json TEXT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    );"""


def _migrate_pending_receipts(conn):
    """Called inside init_db's write transaction; preserve every journal verbatim."""
    indexes = conn.execute("PRAGMA index_list(api_pending_receipts)").fetchall()
    has_old_unique = any(
        index["unique"] and
        [column["name"] for column in conn.execute(
            "SELECT name FROM pragma_index_info(?) ORDER BY seqno", (index["name"],))]
        == ["user_id", "file_hash"]
        for index in indexes
    )
    if has_old_unique:
        conn.execute(_PENDING_SCHEMA.format(table="api_pending_receipts_rebuilt"))
        columns = "id,user_id,filename,relative_path,file_hash,prediction_json,analysis_json,state,created_at,expires_at,result_json"
        conn.execute(f"INSERT INTO api_pending_receipts_rebuilt ({columns}) SELECT {columns} FROM api_pending_receipts")
        conn.execute("DROP TABLE api_pending_receipts")
        conn.execute("ALTER TABLE api_pending_receipts_rebuilt RENAME TO api_pending_receipts")
    conn.execute("CREATE INDEX IF NOT EXISTS api_pending_user_hash ON api_pending_receipts(user_id,file_hash)")


class PendingReceiptDuplicateError(Exception):
    pass


_ACTIVE_PENDING_SQL = "state IN ('pending','confirming','cancelling') AND julianday(expires_at) > julianday(?)"

def init_db():
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            email TEXT,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS registration_challenges (
            id TEXT PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            code_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            resend_after TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL DEFAULT 'pending'
                CHECK(state IN ('pending', 'used', 'delivery_failed')),
            completed_user_id INTEGER NULL,
            FOREIGN KEY(completed_user_id) REFERENCES users(id) ON DELETE SET NULL
        );
        """)

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS password_reset_challenges (
            id TEXT PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            user_id INTEGER NULL,
            code_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL DEFAULT 'pending'
                CHECK(state IN ('pending', 'used', 'delivery_failed')),
            completed_at TEXT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL
        );
        """)

        cursor.execute("""CREATE TABLE IF NOT EXISTS email_links (
            token_hash TEXT PRIMARY KEY, kind TEXT NOT NULL,
            challenge_id TEXT NOT NULL, code_hash TEXT NOT NULL,
            expires_at REAL NOT NULL, UNIQUE(kind, challenge_id)
        )""")
        cursor.execute("""CREATE TABLE IF NOT EXISTS welcome_deliveries (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            claimed INTEGER NOT NULL DEFAULT 0
        )""")

        cursor.execute("""CREATE TABLE IF NOT EXISTS email_outbox (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL,
            challenge_id TEXT, user_id INTEGER, payload TEXT,
            expires_at REAL NOT NULL, available_at REAL NOT NULL,
            state TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
            lease TEXT, lease_until REAL, resolved INTEGER NOT NULL DEFAULT 0
        )""")
        cursor.execute("CREATE INDEX IF NOT EXISTS email_outbox_due ON email_outbox(state,available_at)")

        # Миграция для баз, созданных до появления email / восстановления пароля
        for column_def in ["email TEXT"]:
            try:
                cursor.execute(f"ALTER TABLE users ADD COLUMN {column_def}")
            except sqlite3.OperationalError:
                pass  # колонка уже существует

        # Additive account preferences: existing accounts remain unselected.
        user_columns = {row[1] for row in cursor.execute("PRAGMA table_info(users)")}
        for name in ('primary_currency', 'currency_selected_at'):
            if name not in user_columns:
                cursor.execute(f"ALTER TABLE users ADD COLUMN {name} TEXT")

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS password_reset_codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            code_hash TEXT NOT NULL,
            expires_at REAL NOT NULL,
            used INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id)
        );
        """)

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            company TEXT NOT NULL,
            category TEXT NOT NULL,
            amount REAL NOT NULL,
            filename TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id)
        );
        """)

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_sessions (
            session_token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            fingerprint TEXT NOT NULL,
            last_active REAL NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users (id)
        );
        """)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS api_sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """)
        cursor.execute(_PENDING_SCHEMA.format(table="api_pending_receipts"))
        _migrate_pending_receipts(conn)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS expense_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            expense_id INTEGER NOT NULL,
            predicted_merchant TEXT,
            final_merchant TEXT,
            predicted_category TEXT,
            final_category TEXT,
            predicted_total REAL,
            final_total REAL,
            predicted_date TEXT,
            final_date TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (expense_id) REFERENCES expenses(id) ON DELETE CASCADE
        );
        """)
        expense_columns = {row[1] for row in cursor.execute("PRAGMA table_info(expenses)")}
        if "file_hash" not in expense_columns:
            cursor.execute("ALTER TABLE expenses ADD COLUMN file_hash TEXT")
        # Nullable additive receipt metadata; legacy rows remain NULL.
        for name in ('transaction_time', 'receipt_number', 'receipt_identity_json', 'currency', 'currency_source'):
            if name not in expense_columns:
                cursor.execute(f"ALTER TABLE expenses ADD COLUMN {name} TEXT")
        cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS expenses_file_hash ON expenses(user_id, file_hash) WHERE file_hash IS NOT NULL")
        columns = {row[1] for row in cursor.execute("PRAGMA table_info(user_sessions)")}
        if "expires_at" not in columns:
            cursor.execute("ALTER TABLE user_sessions ADD COLUMN expires_at REAL NOT NULL DEFAULT 0")
        cursor.execute("CREATE TABLE IF NOT EXISTS cookie_tickets (ticket_hash TEXT PRIMARY KEY, session_token TEXT NOT NULL, expires_at REAL NOT NULL)")
        cursor.execute("CREATE TABLE IF NOT EXISTS auth_attempts (scope TEXT NOT NULL, identity TEXT NOT NULL, attempted_at REAL NOT NULL)")
        cursor.execute("CREATE INDEX IF NOT EXISTS auth_attempts_lookup ON auth_attempts(scope, identity, attempted_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS expenses_user ON expenses(user_id)")
        migrate_category_columns(conn, 'expenses', ('category',))
        migrate_category_columns(conn, 'expense_feedback', ('predicted_category', 'final_category'))

EMAIL_REGEX = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
RESET_CODE_TTL_SECONDS = 15 * 60  # код действителен 15 минут

def is_valid_email(email: str) -> bool:
    return bool(email) and bool(re.match(EMAIL_REGEX, email.strip()))

def generate_reset_code() -> str:
    """6-значный числовой код для письма восстановления пароля."""
    return f"{secrets.randbelow(1_000_000):06d}"

def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")

def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False

def email_exists(email):
    normalized = email.strip().lower()
    with closing(get_connection()) as conn:
        return conn.execute(
            "SELECT 1 FROM users WHERE lower(trim(email))=? OR lower(trim(username))=? LIMIT 1",
            (normalized, normalized),
        ).fetchone() is not None


class RegistrationUserExistsError(Exception):
    pass


class RegistrationUnavailableError(Exception):
    pass


def _insert_registration_user(conn, name, normalized_email, password_hash):
    if conn.execute(
        "SELECT 1 FROM users WHERE lower(trim(email))=? OR lower(trim(username))=? LIMIT 1",
        (normalized_email, normalized_email),
    ).fetchone():
        raise RegistrationUserExistsError()
    return conn.execute(
        "INSERT INTO users (username, name, email, password_hash) VALUES (?, ?, ?, ?)",
        (normalized_email, name.strip(), normalized_email, password_hash),
    ).lastrowid


def register_user(name, password, email):
    """Регистрирует пользователя. Логином служит сам email — отдельного поля
    'логин' в интерфейсе больше нет."""
    error = validate_password(password)
    if error:
        return False, error
    if not name.strip():
        return False, "Укажите имя."
    conn = get_connection()
    cursor = conn.cursor()

    if not is_valid_email(email):
        conn.close()
        return False, "Некорректный email."

    normalized_email = email.strip().lower()
    pwd_hash = hash_password(password)
    try:
        # Проверка и вставка в одной транзакции защищают от двух регистраций одновременно.
        cursor.execute("BEGIN IMMEDIATE")
        _insert_registration_user(conn, name, normalized_email, pwd_hash)
        conn.commit()
        return True, "Успешная регистрация!"
    except RegistrationUserExistsError:
        return False, "Этот email уже зарегистрирован. Войдите или восстановите пароль."
    except sqlite3.IntegrityError:
        return False, "Пользователь с таким email уже зарегистрирован."
    finally:
        conn.close()

def authenticate(username, password):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE username = ?", (username.strip().lower(),))
    user = cursor.fetchone()
    conn.close()

    if user and verify_password(password, user["password_hash"]):
        return dict(user)
    return None

def _account_user(conn, user_id):
    row = conn.execute("""SELECT id, email, name, primary_currency,
        primary_currency IS NULL AS currency_selection_required,
        NOT EXISTS(SELECT 1 FROM expenses WHERE user_id=users.id) AS currency_change_allowed
        FROM users WHERE id=?""", (user_id,)).fetchone()
    if row is None:
        return None
    return {**dict(row), 'currency_selection_required': bool(row['currency_selection_required']),
            'currency_change_allowed': bool(row['currency_change_allowed'])}


def get_user_by_id(user_id: int):
    """Return only public account fields, or None if the user no longer exists."""
    with closing(get_connection()) as conn:
        return _account_user(conn, user_id)


class AccountCurrencyConflictError(Exception):
    pass


def set_account_currency(user_id: int, currency: str):
    """First selection and same-value retries always allowed; no expense relabeling.

    currency_change_allowed describes changing to another value, not retrying.
    The write lock serializes the decision with expense creation/deletion.
    """
    from account_currency import validate_currency
    currency = validate_currency(currency)
    with closing(get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        user = _account_user(conn, user_id)
        if user is None or user['primary_currency'] == currency:
            return user
        if user['primary_currency'] is not None and not user['currency_change_allowed']:
            raise AccountCurrencyConflictError()
        conn.execute('UPDATE users SET primary_currency=?, currency_selected_at=? WHERE id=?',
                     (currency, datetime.now(timezone.utc).isoformat(), user_id))
        return _account_user(conn, user_id)


def authenticate_api_email_credentials(email: str, password: str):
    """Internal verified credentials; the hash must never leave the server."""
    with closing(get_connection()) as conn:
        users = conn.execute(
            "SELECT id, password_hash FROM users WHERE lower(trim(email))=? LIMIT 2",
            (email.strip().lower(),),
        ).fetchall()
    # Ambiguous legacy email records must not authenticate an arbitrary user.
    if len(users) == 1 and verify_password(password, users[0]["password_hash"]):
        return dict(users[0])
    return None


def authenticate_api_email(email: str, password: str):
    user = authenticate_api_email_credentials(email, password)
    return user["id"] if user is not None else None


def create_password_reset_code(email: str):
    """Генерирует и сохраняет (в виде хеша) код сброса пароля для владельца email.
    Возвращает сам код в открытом виде (для отправки письма) или None, если email не найден.
    Не сообщает наружу, найден ли email — вызывающий код должен показывать одинаковое
    сообщение независимо от результата, чтобы не давать перечислять зарегистрированные адреса."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM users WHERE email = ?", (email.strip().lower(),))
    user = cursor.fetchone()

    if not user:
        conn.close()
        return None

    # Гасим все неиспользованные коды для этого пользователя — активен только последний
    cursor.execute(
        "DELETE FROM password_reset_codes WHERE user_id = ? AND used = 0",
        (user["id"],)
    )

    code = generate_reset_code()
    code_hash = hash_password(code)
    expires_at = time.time() + RESET_CODE_TTL_SECONDS
    cursor.execute(
        "INSERT INTO password_reset_codes (user_id, code_hash, expires_at) VALUES (?, ?, ?)",
        (user["id"], code_hash, expires_at)
    )
    conn.commit()
    conn.close()
    return code

def reset_password_with_email_code(email: str, code: str, new_password: str):
    error = validate_password(new_password)
    if error:
        return False, error
    if not allow_auth_attempt("reset_verify", email, 5, 900):
        return False, "Слишком много попыток. Повторите через 15 минут."
    if not re.fullmatch(r"[0-9]{6}", code.strip()):
        return False, "Неверный email или код."
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM users WHERE email = ?", (email.strip().lower(),))
    user = cursor.fetchone()

    if not user:
        conn.close()
        return False, "Неверный email или код."

    cursor.execute("""
        SELECT id, code_hash, expires_at FROM password_reset_codes
        WHERE user_id = ? AND used = 0
        ORDER BY id DESC LIMIT 1
    """, (user["id"],))
    reset_row = cursor.fetchone()

    if not reset_row:
        conn.close()
        return False, "Код не найден или уже использован. Запросите новый."

    if time.time() > reset_row["expires_at"]:
        conn.close()
        return False, "Срок действия кода истёк. Запросите новый."

    if not verify_password(code.strip(), reset_row["code_hash"]):
        conn.close()
        return False, "Неверный email или код."

    new_password_hash = hash_password(new_password)
    cursor.execute("UPDATE password_reset_codes SET used = 1 WHERE id = ? AND used = 0 AND expires_at > ?", (reset_row["id"], time.time()))
    if cursor.rowcount != 1:
        conn.rollback()
        conn.close()
        return False, "Код истёк или уже использован."
    cursor.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_password_hash, user["id"]))
    # Гасим активные сессии — если восстанавливали не вы, старая сессия будет закрыта
    cursor.execute("DELETE FROM user_sessions WHERE user_id = ?", (user["id"],))
    cursor.execute("DELETE FROM api_sessions WHERE user_id=?", (user["id"],))
    cursor.execute("DELETE FROM password_reset_codes WHERE user_id=?", (user["id"],))
    cursor.execute("DELETE FROM email_links WHERE kind='reset' AND challenge_id IN (SELECT id FROM password_reset_challenges WHERE user_id=? OR email=?)", (user["id"], email.strip().lower()))
    cursor.execute("DELETE FROM password_reset_challenges WHERE user_id=? OR email=?", (user["id"], email.strip().lower()))
    conn.commit()
    conn.close()
    return True, "Пароль успешно обновлён."

def create_user_session(user_id: int, client_fingerprint: str) -> str:
    conn = get_connection()
    cursor = conn.cursor()
    token = secrets.token_urlsafe(32)
    now = time.time()
    cursor.execute(
        "INSERT OR REPLACE INTO user_sessions (session_token, user_id, fingerprint, last_active, expires_at) VALUES (?, ?, ?, ?, ?)",
        (token, user_id, client_fingerprint, now, now + 7 * 24 * 3600)
    )
    conn.commit()
    conn.close()
    return token

def validate_session(token: str, client_fingerprint: str, max_idle_seconds: int = 1800, touch: bool = True):
    if not isinstance(token, str) or not token or len(token) > 128 or not client_fingerprint:
        return None
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT s.session_token, s.fingerprint, s.last_active, s.expires_at, u.id, u.username, u.name
        FROM user_sessions s
        JOIN users u ON s.user_id = u.id
        WHERE s.session_token = ?
    """, (token,))
    row = cursor.fetchone()

    if not row:
        conn.close()
        return None

    if row["fingerprint"] != client_fingerprint:
        cursor.execute("DELETE FROM user_sessions WHERE session_token = ?", (token,))
        conn.commit()
        conn.close()
        return None

    now = time.time()
    last_active = row["last_active"]

    if (now - last_active) > max_idle_seconds or now >= row["expires_at"]:
        cursor.execute("DELETE FROM user_sessions WHERE session_token = ?", (token,))
        conn.commit()
        conn.close()
        return None

    if touch:
        cursor.execute("UPDATE user_sessions SET last_active = ? WHERE session_token = ?", (now, token))
    conn.commit()
    conn.close()

    return {"id": row["id"], "username": row["username"], "name": row["name"]}

def destroy_session(token: str):
    if not token:
        return
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM user_sessions WHERE session_token = ?", (token,))
    conn.commit()
    conn.close()

def _create_api_session(user_id: int, token_hash: str, expires_at: str, expected_password_hash=None):
    """Store a caller-computed SHA-256 hex digest, never a raw bearer token.

    expires_at is ISO-8601; timestamps without an offset are interpreted as UTC.
    Stored timestamps are normalized to UTC.
    """
    if not isinstance(token_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", token_hash):
        raise ValueError("Expected a SHA-256 hex token hash")
    expiry = datetime.fromisoformat(expires_at)
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        if expected_password_hash is not None and not _password_unchanged(conn, user_id, expected_password_hash):
            return False
        conn.execute(
            "INSERT INTO api_sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash, user_id, datetime.now(timezone.utc).isoformat(),
             expiry.astimezone(timezone.utc).isoformat()),
        )

    return True


def create_api_session(user_id: int, token_hash: str, expires_at: str):
    _create_api_session(user_id, token_hash, expires_at)


def create_api_session_if_password_unchanged(user_id, expected_password_hash, token_hash, expires_at):
    if not isinstance(expected_password_hash, str):
        return False
    return _create_api_session(user_id, token_hash, expires_at, expected_password_hash)


def get_api_session_user_id(token_hash: str):
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT user_id, expires_at FROM api_sessions WHERE token_hash=?", (token_hash,)
        ).fetchone()
    if row is None:
        return None
    try:
        expiry = datetime.fromisoformat(row["expires_at"])
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None
    return row["user_id"] if expiry > datetime.now(timezone.utc) else None


def delete_api_session(token_hash: str):
    with closing(get_connection()) as conn, conn:
        conn.execute("DELETE FROM api_sessions WHERE token_hash=?", (token_hash,))


def delete_user_api_sessions(user_id: int):
    with closing(get_connection()) as conn, conn:
        conn.execute("DELETE FROM api_sessions WHERE user_id=?", (user_id,))


def create_api_pending_receipt(user_id: int, pending_id: str, filename: str,
                               relative_path: str, file_hash: str,
                               prediction_json: str, analysis_json: str, expires_at: str):
    """Persist opaque JSON strings; domain serialization belongs to the caller."""
    if not isinstance(prediction_json, str) or not isinstance(analysis_json, str):
        raise TypeError("Pending JSON values must be strings")
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        now = datetime.now(timezone.utc).isoformat()
        if conn.execute(
            "SELECT 1 FROM api_pending_receipts WHERE user_id=? AND file_hash=? AND " + _ACTIVE_PENDING_SQL,
            (user_id, file_hash, now)).fetchone():
            raise PendingReceiptDuplicateError()
        conn.execute("""
            INSERT INTO api_pending_receipts
                (id, user_id, filename, relative_path, file_hash,
                 prediction_json, analysis_json, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (pending_id, user_id, filename, relative_path, file_hash,
              prediction_json, analysis_json, datetime.now(timezone.utc).isoformat(), expires_at))


def get_api_pending_receipt(user_id: int, pending_id: str):
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT * FROM api_pending_receipts WHERE id=? AND user_id=?",
                           (pending_id, user_id)).fetchone()
    return dict(row) if row is not None else None


def get_user_api_pending_hashes(user_id: int):
    # Completed journals describe past operations, not active upload reservations.
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT file_hash FROM api_pending_receipts WHERE user_id=? AND " + _ACTIVE_PENDING_SQL,
            (user_id, datetime.now(timezone.utc).isoformat())).fetchall()
    return [row["file_hash"] for row in rows]


def delete_api_pending_receipt(user_id: int, pending_id: str):
    with closing(get_connection()) as conn, conn:
        conn.execute("DELETE FROM api_pending_receipts WHERE id=? AND user_id=?", (pending_id, user_id))


def transition_api_pending_receipt(user_id: int, pending_id: str,
                                   expected_state: str, new_state: str) -> bool:
    with closing(get_connection()) as conn, conn:
        cursor = conn.execute("""
            UPDATE api_pending_receipts SET state=?
            WHERE id=? AND user_id=? AND state=?
        """, (new_state, pending_id, user_id, expected_state))
        return cursor.rowcount == 1


def claim_api_pending_confirmation(user_id: int, pending_id: str, confirmation_json: str) -> bool:
    """Atomically claim a pending receipt and persist the opaque confirmation journal."""
    if not isinstance(confirmation_json, str):
        raise TypeError("Confirmation JSON must be a string")
    with closing(get_connection()) as conn, conn:
        cursor = conn.execute("""
            UPDATE api_pending_receipts SET state='confirming', result_json=?
            WHERE id=? AND user_id=? AND state='pending'
        """, (confirmation_json, pending_id, user_id))
        return cursor.rowcount == 1


def complete_api_pending_confirmation(user_id, pending_id, expected_claim_json, result_json) -> bool:
    if not isinstance(expected_claim_json, str) or not isinstance(result_json, str):
        raise TypeError("Confirmation JSON values must be strings")
    with closing(get_connection()) as conn, conn:
        cursor = conn.execute("""
            UPDATE api_pending_receipts SET state='confirmed', result_json=?
            WHERE id=? AND user_id=? AND state='confirming' AND result_json=?
        """, (result_json, pending_id, user_id, expected_claim_json))
        return cursor.rowcount == 1


def reset_api_pending_confirmation(user_id, pending_id, expected_claim_json) -> bool:
    with closing(get_connection()) as conn, conn:
        cursor = conn.execute("""
            UPDATE api_pending_receipts SET state='pending', result_json=NULL
            WHERE id=? AND user_id=? AND state='confirming' AND result_json=?
        """, (pending_id, user_id, expected_claim_json))
        return cursor.rowcount == 1


def replace_api_pending_confirmation_claim(user_id, pending_id, expected_claim_json, new_claim_json) -> bool:
    if not isinstance(expected_claim_json, str) or not isinstance(new_claim_json, str):
        raise TypeError("Confirmation JSON values must be strings")
    with closing(get_connection()) as conn, conn:
        cursor = conn.execute("""
            UPDATE api_pending_receipts SET result_json=?
            WHERE id=? AND user_id=? AND state='confirming' AND result_json=?
        """, (new_claim_json, pending_id, user_id, expected_claim_json))
        return cursor.rowcount == 1


def get_user_expenses(user_id: int, *, include_currency=False) -> pd.DataFrame:
    conn = get_connection()
    # API metadata is opt-in; the legacy editable table keeps its existing columns.
    currency_columns = ', currency, currency_source' if include_currency else ''
    query = f"""
        SELECT id, date as "Дата", company as "Организация",
               category as "Категория", amount as "Сумма (€)", filename as "Файл"{currency_columns}
        FROM expenses
        WHERE user_id = ?
        ORDER BY date DESC, id DESC
    """
    df = pd.read_sql_query(query, conn, params=(user_id,))
    conn.close()
    if include_currency:
        # Mixed legacy/new rows may represent SQL NULL as pandas NaN.
        for column in ('currency', 'currency_source'):
            df[column] = df[column].astype(object).where(df[column].notna(), None)
    df["Категория"] = df["Категория"].map(normalize_category)
    return df

class DuplicatePurchaseCandidateError(Exception):
    """No business writes performed; explicit confirmation is required."""
    def __init__(self, reason='insufficient_identity'):
        self.reason = reason
        super().__init__(reason)


class ExactReceiptDuplicateError(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


class ReceiptItemsUnavailableError(Exception):
    """OCR receipt persistence is temporarily unavailable; no expense was inserted."""


def _expense_currency_snapshot(conn, user_id):
    """Caller holds BEGIN IMMEDIATE. Never read OCR or relabel an existing row."""
    from account_currency import ExpenseCurrencySource, validate_currency
    row = conn.execute('SELECT primary_currency FROM users WHERE id=?', (user_id,)).fetchone()
    if row is None or row[0] is None:
        return None, None
    return validate_currency(row[0]), ExpenseCurrencySource.ACCOUNT_PRIMARY.value


def add_expense(user_id: int, date: str, company: str, category: str, amount: float, filename: str, file_hash=None, *, feedback=None, item_source=None, confirm_duplicate=None, receipt_identity=None):
    values = expense_values({"Дата": date, "Организация": company, "Категория": category,
                             "Сумма (€)": amount, "Файл": filename})
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        if re.fullmatch(r"rec_[a-f0-9]{64}\.[a-z]+", filename):
            prefix = filename.rsplit(".", 1)[0] + ".%"
            if conn.execute("SELECT 1 FROM expenses WHERE user_id=? AND filename LIKE ?", (user_id, prefix)).fetchone():
                if confirm_duplicate is not None:
                    raise ExactReceiptDuplicateError("same_file")
                raise ValueError("Этот файл уже сохранён.")
        if file_hash and conn.execute("SELECT 1 FROM expenses WHERE user_id=? AND (file_hash=? OR filename LIKE ?)", (user_id, file_hash, f"rec_{file_hash}.%")).fetchone():
            if confirm_duplicate is not None:
                raise ExactReceiptDuplicateError("same_file")
            raise ValueError("Этот файл уже сохранён.")
        # Same predicate as is_expense_duplicate, under the write lock: no
        # concurrent writer can insert between this check and the save.
        if confirm_duplicate is not None:
            kind, reason = _receipt_duplicate_policy(conn, user_id, date, company, amount, receipt_identity)
            if kind == 'exact':
                raise ExactReceiptDuplicateError(reason)
            if kind == 'possible' and not confirm_duplicate:
                raise DuplicatePurchaseCandidateError(reason)
        # Check under the write lock, after duplicate checks but before any
        # expense/feedback insert. Never silently discard opted-in OCR evidence.
        if item_source is not None and os.environ.get('QINNDY_ASSISTANT_ITEMS_ENABLED') == '1':
            from assistant_foundation.migrations import ready
            if not ready(conn):
                raise ReceiptItemsUnavailableError()
        currency, currency_source = _expense_currency_snapshot(conn, user_id)
        cursor = conn.execute("INSERT INTO expenses (date, company, category, amount, filename, user_id, file_hash, currency, currency_source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                              (*values, user_id, file_hash, currency, currency_source))
        expense_id = cursor.lastrowid
        if receipt_identity is not None:
            import json
            from receipt_identity import reliable_value
            conn.execute("UPDATE expenses SET transaction_time=?, receipt_number=?, receipt_identity_json=? WHERE id=?",
                (reliable_value(receipt_identity, 'transaction_time'), reliable_value(receipt_identity, 'receipt_number'),
                 json.dumps(receipt_identity, ensure_ascii=False, allow_nan=False), expense_id))
        if feedback is not None:
            feedback = tuple(normalize_category(value) if index in (2, 3) and value is not None else value
                             for index, value in enumerate(feedback))
            conn.execute("""
                INSERT INTO expense_feedback
                (user_id, expense_id, predicted_merchant, final_merchant,
                 predicted_category, final_category, predicted_total, final_total,
                 predicted_date, final_date)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (user_id, expense_id, *feedback))
        if item_source is not None:
            from assistant_foundation.writer import enabled, save
            if enabled(conn):
                save(conn, user_id, expense_id, item_source, amount)
        return expense_id


def get_merchant_correction(user_id: int, predicted_merchant: str):
    from merchant_memory import lookup_rule
    return lookup_rule(user_id, predicted_merchant, path=Path(DB_PATH).parent / 'merchant_memory.db')


def receipt_duplicate_policy(user_id, date, company, amount, identity):
    """Read-only classification for response/journal metadata; save rechecks atomically."""
    with closing(get_connection()) as conn:
        return _receipt_duplicate_policy(conn, user_id, date, company, amount, identity)


def _receipt_duplicate_policy(conn, user_id, date, company, amount, identity):
    import json
    from receipt_identity import classify, reliable_value
    possible = None
    for row in conn.execute("""SELECT transaction_time,receipt_number,receipt_identity_json
        FROM expenses WHERE user_id=? AND date=? AND company=? AND ABS(amount - ?) < 0.001
        ORDER BY id""", (user_id, date, company, amount)):
        try:
            existing = json.loads(row['receipt_identity_json']) if row['receipt_identity_json'] else None
        except (ValueError, TypeError):
            existing = None
        # A corrupted/mismatched materialized value cannot become hard evidence.
        if (reliable_value(existing, 'transaction_time') != row['transaction_time'] or
                reliable_value(existing, 'receipt_number') != row['receipt_number']):
            existing = None
        kind, reason = classify(identity, existing)
        if kind == 'exact':
            return kind, reason
        if kind == 'possible':
            possible = reason if possible != 'conflicting_identifiers' else possible
    return ('possible', possible) if possible else ('distinct', 'no_duplicate_candidate')


def _is_expense_duplicate(conn, user_id, date, company, amount) -> bool:
    return conn.execute("""
        SELECT 1 FROM expenses
        WHERE user_id = ? AND date = ? AND company = ? AND ABS(amount - ?) < 0.001
        LIMIT 1
    """, (user_id, date, company, amount)).fetchone() is not None


def is_expense_duplicate(user_id: int, date: str, company: str, amount: float) -> bool:
    with closing(get_connection()) as conn:
        return _is_expense_duplicate(conn, user_id, date, company, amount)

EXPENSE_COLUMNS = ["Дата", "Организация", "Категория", "Сумма (€)", "Файл"]


def validate_password(password):
    if len(password) < 6:
        return "Пароль должен содержать не менее 6 символов."
    if len(password.encode("utf-8")) > 72:
        return "Пароль слишком длинный: максимум 72 байта UTF-8."
    return None


def allow_auth_attempt(scope, identity, limit, window):
    now = time.time()
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM auth_attempts WHERE attempted_at < ?", (now - 86400,))
        count = conn.execute("SELECT count(*) FROM auth_attempts WHERE scope=? AND identity=? AND attempted_at > ?",
                             (scope, identity.strip().lower(), now-window)).fetchone()[0]
        if count >= limit:
            return False
        conn.execute("INSERT INTO auth_attempts VALUES (?, ?, ?)", (scope, identity.strip().lower(), now))
    return True


def expense_values(row):
    try:
        raw_date = row["Дата"]
        if pd.isna(raw_date):
            raise ValueError()
        parsed_date = date.fromisoformat(str(raw_date))
        amount = float(row["Сумма (€)"])
        if not math.isfinite(amount) or amount == 0:
            raise ValueError()
        values = []
        for column in ["Организация", "Категория"]:
            value = row[column]
            if pd.isna(value) or not str(value).strip():
                raise ValueError()
            text = str(value).strip()
            if column == "Категория":
                text = normalize_category(text)
            values.append(text)
        filename = row.get("Файл")
        filename = f"manual {parsed_date.isoformat()}" if pd.isna(filename) or not filename else str(filename)
        return (parsed_date.isoformat(), *values, round(amount, 2), filename)
    except (ValueError, TypeError, KeyError):
        raise ValueError("Проверьте строки: нужны корректная дата, организация, категория и ненулевая конечная сумма.") from None


class ExpenseConflictError(ValueError):
    """The stored expense no longer matches the supplied server snapshot."""


def sync_user_expenses(user_id, updated_df, original_df):
    """Применяет изменения по ID; устаревшие изменения отклоняются целиком."""
    original = {int(row["id"]): row for _, row in original_df.iterrows()}
    updated, added = {}, []
    for _, row in updated_df.iterrows():
        values = expense_values(row)
        if pd.isna(row.get("id")):
            added.append(values)
        else:
            record_id = int(row["id"])
            if record_id not in original or record_id in updated:
                raise ValueError("Некорректный идентификатор записи. Обновите таблицу.")
            updated[record_id] = values
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        for record_id, old_row in original.items():
            old_values = tuple(old_row[c] for c in EXPENSE_COLUMNS)
            new_values = updated.get(record_id)
            if new_values == old_values:
                continue
            current = conn.execute("SELECT date, company, category, amount, filename FROM expenses WHERE id=? AND user_id=?", (record_id, user_id)).fetchone()
            if current is None or tuple(current) != old_values:
                raise ExpenseConflictError("Запись изменена в другой вкладке. Обновите таблицу и повторите правки.")
            if new_values is None:
                conn.execute("DELETE FROM expenses WHERE id=? AND user_id=?", (record_id, user_id))
            else:
                conn.execute("UPDATE expenses SET date=?, company=?, category=?, amount=?, filename=? WHERE id=? AND user_id=?", (*new_values, record_id, user_id))
        if added:
            currency, currency_source = _expense_currency_snapshot(conn, user_id)
            conn.executemany("INSERT INTO expenses (date, company, category, amount, filename, user_id, currency, currency_source) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                             [(*values, user_id, currency, currency_source) for values in added])


def has_receipt_hash(user_id, file_hash):
    with closing(get_connection()) as conn:
        return conn.execute("SELECT 1 FROM expenses WHERE user_id=? AND (file_hash=? OR filename LIKE ?)",
                            (user_id, file_hash, f"rec_{file_hash}.%")).fetchone() is not None


def get_expense_by_file_hash(user_id: int, file_hash: str):
    """Owner-scoped expense and its feedback, for confirmation recovery."""
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT * FROM expenses WHERE user_id=? AND file_hash=?",
                           (user_id, file_hash)).fetchone()
        if row is None:
            return None
        result = dict(row)
        feedback = conn.execute(
            "SELECT * FROM expense_feedback WHERE user_id=? AND expense_id=? ORDER BY id DESC LIMIT 1",
            (user_id, row["id"])).fetchone()
        result["feedback"] = dict(feedback) if feedback is not None else None
        return result


def get_user_expense(user_id: int, expense_id: int):
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT * FROM expenses WHERE id=? AND user_id=?",
                           (expense_id, user_id)).fetchone()
    return dict(row) if row is not None else None


def list_user_api_pending_receipts(user_id: int):
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT * FROM api_pending_receipts WHERE user_id=? ORDER BY created_at DESC, id DESC",
            (user_id,)).fetchall()
    return [dict(row) for row in rows]


def list_expired_api_pending_receipts(user_id: int, now: str):
    with closing(get_connection()) as conn:
        rows = conn.execute("""
            SELECT * FROM api_pending_receipts
            WHERE user_id=? AND state IN ('pending','cancelling')
              AND julianday(expires_at) <= julianday(?)
            ORDER BY created_at, id
        """, (user_id, now)).fetchall()
    return [dict(row) for row in rows]


def create_or_replace_registration_challenge(challenge_id, email, code_hash,
                                             created_at, expires_at, resend_after, *, delivery=None):
    """Email is already normalized; code_hash is opaque to this DB layer."""
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            INSERT INTO registration_challenges
                (id,email,code_hash,created_at,expires_at,resend_after)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(email) DO UPDATE SET
                id=excluded.id, code_hash=excluded.code_hash,
                created_at=excluded.created_at, expires_at=excluded.expires_at,
                resend_after=excluded.resend_after, attempts=0,
                state='pending', completed_user_id=NULL
        """, (challenge_id, email, code_hash, created_at, expires_at, resend_after))
        if delivery is not None:
            import email_outbox
            email_outbox.insert(conn, 'registration', challenge_id, code_hash, expires_at, delivery)


def get_registration_challenge(challenge_id):
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT * FROM registration_challenges WHERE id=?", (challenge_id,)).fetchone()
    return dict(row) if row is not None else None


def increment_registration_challenge_attempts(challenge_id, expected_state="pending", *, max_attempts=None):
    if expected_state != "pending":
        return None
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute("""
            UPDATE registration_challenges SET attempts=attempts+1
            WHERE id=? AND state='pending' AND (? IS NULL OR attempts < ?)
        """, (challenge_id, max_attempts, max_attempts))
        if cursor.rowcount != 1:
            return None
        return conn.execute("SELECT attempts FROM registration_challenges WHERE id=?",
                            (challenge_id,)).fetchone()["attempts"]


def mark_registration_challenge_delivery_failed(challenge_id):
    with closing(get_connection()) as conn, conn:
        cursor = conn.execute("""
            UPDATE registration_challenges SET state='delivery_failed'
            WHERE id=? AND state='pending'
        """, (challenge_id,))
        return cursor.rowcount == 1


def complete_registration_challenge(challenge_id, completed_user_id) -> bool:
    with closing(get_connection()) as conn, conn:
        cursor = conn.execute("""
            UPDATE registration_challenges SET state='used', completed_user_id=?
            WHERE id=? AND state='pending'
        """, (completed_user_id, challenge_id))
        return cursor.rowcount == 1


def get_completed_registration_user_id(challenge_id):
    with closing(get_connection()) as conn:
        row = conn.execute("""
            SELECT completed_user_id FROM registration_challenges WHERE id=? AND state='used'
        """, (challenge_id,)).fetchone()
    return row["completed_user_id"] if row is not None else None


def complete_registration_with_user(challenge_id, expected_code_hash, name, password_hash, now):
    """Create user and consume challenge together; bcrypt runs before this transaction."""
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM registration_challenges WHERE id=?", (challenge_id,)).fetchone()
        if row is not None and row['state'] == 'used':
            return row['completed_user_id']
        if (row is None or row['state'] != 'pending'
                or row['code_hash'] != expected_code_hash or row['attempts'] >= 5
                or datetime.fromisoformat(row['expires_at']) <= now):
            raise RegistrationUnavailableError()
        user_id = _insert_registration_user(conn, name, row['email'], password_hash)
        conn.execute("UPDATE registration_challenges SET state='used', completed_user_id=? WHERE id=?",
                     (user_id, challenge_id))
        if conn.execute("SELECT 1 FROM email_links WHERE kind='registration' AND challenge_id=?",
                        (challenge_id,)).fetchone():
            conn.execute('INSERT OR IGNORE INTO welcome_deliveries(user_id) VALUES (?)', (user_id,))
            import email_outbox
            email_outbox.enqueue_welcome(conn, user_id, row['email'])
        return user_id


def create_or_replace_password_reset_challenge(challenge_id, email, user_id, code_hash,
                                               created_at, expires_at, *, delivery=None):
    """Store normalized email and opaque hash; policy belongs to the service."""
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM email_links WHERE kind='reset' AND challenge_id IN "
                     "(SELECT id FROM password_reset_challenges WHERE email=?)", (email,))
        conn.execute("""
            INSERT INTO password_reset_challenges
                (id,email,user_id,code_hash,created_at,expires_at)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(email) DO UPDATE SET
                id=excluded.id, user_id=excluded.user_id, code_hash=excluded.code_hash,
                created_at=excluded.created_at, expires_at=excluded.expires_at,
                attempts=0, state='pending', completed_at=NULL
        """, (challenge_id, email, user_id, code_hash, created_at, expires_at))
        if delivery is not None:
            import email_outbox
            email_outbox.insert(conn, 'reset', challenge_id, code_hash, expires_at, delivery)


def get_password_reset_challenge(challenge_id):
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT * FROM password_reset_challenges WHERE id=?", (challenge_id,)).fetchone()
    return dict(row) if row is not None else None


def increment_password_reset_challenge_attempts(challenge_id, expected_state="pending", *, max_attempts=None):
    if expected_state != "pending":
        return None
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute("""
            UPDATE password_reset_challenges SET attempts=attempts+1
            WHERE id=? AND state='pending' AND (? IS NULL OR attempts < ?)
        """, (challenge_id, max_attempts, max_attempts))
        if cursor.rowcount != 1:
            return None
        return conn.execute("SELECT attempts FROM password_reset_challenges WHERE id=?",
                            (challenge_id,)).fetchone()["attempts"]


def mark_password_reset_challenge_delivery_failed(challenge_id):
    with closing(get_connection()) as conn, conn:
        cursor = conn.execute("""
            UPDATE password_reset_challenges SET state='delivery_failed'
            WHERE id=? AND state='pending'
        """, (challenge_id,))
        return cursor.rowcount == 1


def complete_password_reset_challenge(challenge_id, completed_at) -> bool:
    """Journal-only transition, NOT a password reset transaction.

    Actual reset must later change password, revoke sessions and complete the
    challenge together on one connection in one transaction.
    """
    with closing(get_connection()) as conn, conn:
        cursor = conn.execute("""
            UPDATE password_reset_challenges SET state='used', completed_at=?
            WHERE id=? AND state='pending'
        """, (completed_at, challenge_id))
        return cursor.rowcount == 1


def get_completed_password_reset_challenge(challenge_id):
    with closing(get_connection()) as conn:
        row = conn.execute("""
            SELECT * FROM password_reset_challenges WHERE id=? AND state='used'
        """, (challenge_id,)).fetchone()
    return dict(row) if row is not None else None


def get_password_reset_user_id(email):
    """Resolve normalized email only when exactly one legacy/current user matches."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT id FROM users WHERE lower(trim(email))=? LIMIT 2", (email,)
        ).fetchall()
    return rows[0]['id'] if len(rows) == 1 else None


class PasswordResetUnavailableError(Exception):
    pass


def complete_password_reset_with_challenge(challenge_id, expected_code_hash,
                                           new_password_hash, completed_at, *, link_token_hash=None):
    """Commit password, revocations and journal together; no bcrypt inside lock."""
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute('SELECT * FROM password_reset_challenges WHERE id=?', (challenge_id,)).fetchone()
        now = datetime.now(timezone.utc)
        if (row is None or row['state'] != 'pending'
                or row['code_hash'] != expected_code_hash or row['attempts'] >= 5
                or datetime.fromisoformat(row['expires_at']) <= now):
            raise PasswordResetUnavailableError()
        if link_token_hash is not None:
            link = conn.execute(
                "SELECT 1 FROM email_links WHERE token_hash=? AND kind='reset' "
                "AND challenge_id=? AND code_hash=? AND expires_at>?",
                (link_token_hash, challenge_id, expected_code_hash, time.time()),
            ).fetchone()
            if link is None:
                raise PasswordResetUnavailableError()
        # Also consume links for synthetic/unresolved challenges on success.
        conn.execute("DELETE FROM email_links WHERE kind='reset' AND challenge_id=?", (challenge_id,))
        user_id = row['user_id']
        if user_id is not None:
            user = conn.execute('SELECT id FROM users WHERE id=? AND lower(trim(email))=?',
                                (user_id, row['email'])).fetchone()
            if user is None:
                raise PasswordResetUnavailableError()
            conn.execute('UPDATE users SET password_hash=? WHERE id=?', (new_password_hash, user_id))
            conn.execute("DELETE FROM email_links WHERE kind='reset' AND challenge_id IN (SELECT id FROM password_reset_challenges WHERE user_id=? OR email=?)", (user_id, row["email"]))
            conn.execute('DELETE FROM user_sessions WHERE user_id=?', (user_id,))
            conn.execute('DELETE FROM api_sessions WHERE user_id=?', (user_id,))
            conn.execute('DELETE FROM password_reset_codes WHERE user_id=? AND used=0', (user_id,))
            # Other unfinished challenges must not be recorded as successful resets.
            conn.execute("DELETE FROM password_reset_challenges WHERE (user_id=? OR email=?) AND id<>? AND state<>'used'",
                         (user_id, row["email"], challenge_id))
        conn.execute("UPDATE password_reset_challenges SET state='used', completed_at=? WHERE id=?",
                     (completed_at, challenge_id))


def _password_unchanged(conn, user_id, expected_password_hash):
    row = conn.execute('SELECT password_hash FROM users WHERE id=?', (user_id,)).fetchone()
    return row is not None and row['password_hash'] == expected_password_hash


def create_user_session_if_password_unchanged(user_id, expected_password_hash, client_fingerprint):
    token = secrets.token_urlsafe(32)
    now = time.time()
    with closing(get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        if not _password_unchanged(conn, user_id, expected_password_hash):
            return None
        conn.execute(
            'INSERT INTO user_sessions (session_token,user_id,fingerprint,last_active,expires_at) VALUES (?,?,?,?,?)',
            (token, user_id, client_fingerprint, now, now + 7 * 24 * 3600))
    return token
