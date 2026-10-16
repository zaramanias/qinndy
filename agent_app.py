from categories import CANONICAL_CATEGORIES
from i18n import tr, localized, language, canonical_category, display_frame
import os
import io
import hashlib
import re
from datetime import datetime
import pandas as pd
import streamlit as st
import time
import secrets
import html
from pathlib import Path
from receipt_models import ReceiptResult
from receipt_service import (prepare_receipt, confirm_receipt, cancel_receipt,
                             NoReceiptTextError, DuplicateReceiptFileError,
                             ReceiptFileTooLargeError, ReceiptPreparationError)
from merchant_search import api_key as search_api_key
import mailer
from cookie_policy import show_cookie_policy
from finance_assistant import render_assistant
import persistent_auth
import streamlit.components.v1 as components

# Импортируем методы базы данных
from db import (
    init_db, authenticate, register_user, get_user_expenses,
    add_expense, is_expense_duplicate, sync_user_expenses,
    create_user_session_if_password_unchanged, validate_session, destroy_session,
    create_password_reset_code, reset_password_with_email_code,
    generate_reset_code, is_valid_email, validate_password, allow_auth_attempt, email_exists
)

# Инициализация базы данных при первом запуске
init_db()

# Конфигурация путей
BASE_DIR = str(Path(__file__).resolve().parent)
STORAGE_DIR = os.path.join(BASE_DIR, "storage", "users")
os.makedirs(STORAGE_DIR, exist_ok=True)

st.set_page_config(page_title="Учет расходов", page_icon="🧾", layout="wide")

if 'ui_language' not in st.session_state:
    saved_language = st.context.cookies.get('docagent_language')
    st.session_state['ui_language'] = saved_language if saved_language in ('ru', 'en', 'es') else 'ru'

def save_language(widget_key='_language_select'):
    st.session_state['ui_language'] = st.session_state[widget_key]
    if persistent_auth.is_enabled():
        st.session_state['cookie_action'] = {'action':'language', 'ticket':language(), 'key':secrets.token_hex(12)}

def render_language_selector():
    st.session_state['_language_select'] = language()
    st.session_state['_language_mobile'] = language()
    with st.container(key="language_desktop", horizontal=True, horizontal_alignment="right"):
        st.selectbox("Language / Idioma / Язык", ['ru', 'en', 'es'],
                     format_func=lambda code: {'ru':'Русский', 'en':'English', 'es':'Español'}[code],
                     key='_language_select', on_change=save_language, width=160, label_visibility='collapsed')
    with st.container(key="language_mobile", horizontal=True, horizontal_alignment="right"):
        st.selectbox("Язык / Language / Idioma", ['ru', 'en', 'es'],
                     format_func=lambda code: {'ru':'🇷🇺', 'en':'🇬🇧', 'es':'🇪🇸'}[code],
                     key='_language_mobile', on_change=save_language, args=('_language_mobile',),
                     width=76, label_visibility='collapsed')



# --- ПОДКЛЮЧЕНИЕ СТИЛЕЙ ПО ТИПУ УСТРОЙСТВА ---
DESKTOP_CSS = os.path.join(BASE_DIR, "desktop.css")
MOBILE_CSS = os.path.join(BASE_DIR, "mobile.css")

desktop_style = Path(DESKTOP_CSS).read_text(encoding="utf-8") if os.path.exists(DESKTOP_CSS) else ""
mobile_style = Path(MOBILE_CSS).read_text(encoding="utf-8") if os.path.exists(MOBILE_CSS) else ""
app_style = (Path(BASE_DIR) / "app.css").read_text(encoding="utf-8")
auth_style = (Path(BASE_DIR) / "auth.css").read_text(encoding="utf-8")
theme_style = (Path(BASE_DIR) / "theme.css").read_text(encoding="utf-8")
# Initial paint follows the OS; once known, respect Streamlit's selected theme.
import re
theme_type = st.context.theme.type
palettes = re.findall(r":root\s*\{([^}]+)\}", theme_style)
theme_override = (":root {" + palettes[theme_type == "dark"] + "}"
                  if theme_type in ("light", "dark") else "")
theme_style = theme_style.replace("THEME_OVERRIDE", theme_override)

st.markdown(f"""
<style>
    @media (min-width: 769px) {{
        {desktop_style}
    }}
    @media (max-width: 768px) {{
        {mobile_style}
    }}
    {app_style}
    {auth_style}
    {theme_style}
</style>
""", unsafe_allow_html=True)

def clear_private_session():
    selected_language = language()
    accepted = st.session_state.get("cookies_accepted")
    st.session_state.clear()
    st.session_state["ui_language"] = selected_language
    if accepted is not None:
        st.session_state["cookies_accepted"] = accepted


# --- ПОСТОЯННАЯ СЕССИЯ БРАУЗЕРА ---
def get_client_fingerprint():
    # Смена Wi-Fi не должна отзывать вход; cookie остаётся основным секретом.
    user_agent = st.context.headers.get("user-agent", "")
    return hashlib.sha256(user_agent.encode("utf-8")).hexdigest()

client_fp = get_client_fingerprint()

if persistent_auth.is_enabled() and st.session_state.get("cookie_action"):
    cookie_bridge = components.declare_component("docagent_cookie", path=str(Path(BASE_DIR) / "cookie_component"))
    pending = st.session_state["cookie_action"]
    result = cookie_bridge(action=pending["action"], ticket=pending.get("ticket"), key=pending["key"], default=None)
    if result is None:
        st.info(tr("Сохраняем состояние входа…"))
        st.stop()
    if not result.get("ok"):
        st.error(tr("Не удалось сохранить состояние входа. Проверьте запуск через run_app.py и HTTPS (для localhost HTTPS не требуется)."))
        if st.button(tr("Продолжить без сохранения входа")):
            st.session_state.pop("cookie_action", None)
            st.rerun()
        st.stop()
    if pending["action"] == "language":
        st.session_state["ui_language"] = pending["ticket"]
    if pending["action"] in ("consent", "reject"):
        st.session_state["cookies_accepted"] = pending["action"] == "consent"
    st.session_state.pop("cookie_action", None)
    st.rerun()

# Both choices are remembered; rejection permits a non-persistent login.
consent_cookie = st.context.cookies.get(persistent_auth.CONSENT_COOKIE)
if "cookies_accepted" not in st.session_state:
    if consent_cookie == persistent_auth.CONSENT_VERSION:
        st.session_state["cookies_accepted"] = True
    elif consent_cookie == "rejected":
        st.session_state["cookies_accepted"] = False
if "cookies_accepted" not in st.session_state or st.session_state.get("show_cookie_choices"):
    st.markdown("""<style>
    .st-key-cookie_banner {position:fixed; bottom:0; left:0; right:0;
        width:auto !important; z-index:99999; background:#f4f7fc;
        border:1px solid #cbd5e1; border-radius:18px 18px 0 0; padding:18px 24px;
        box-shadow:0 8px 32px #0003; max-height:55vh; overflow:auto;}
    .stMainBlockContainer {padding-bottom:220px;}
    </style>""", unsafe_allow_html=True)
    with st.container(key="cookie_banner"):
        st.write(tr("Мы используем технические cookie для работы и защиты приложения. "
                 "Нажав «Принять», вы разрешите сохранять вход после обновления страницы. "
                 "Вы можете отклонить сохранение входа и продолжить пользоваться сервисом. "
                 "Изменить выбор можно в разделе «Конфиденциальность и cookie» внизу страницы."))
        st.caption(tr("Cookie входа — до 7 дней. Ваш выбор (включая отказ) сохраняется отдельной cookie на 180 дней."))
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key="cookie_actions"):
            accept = st.button(tr("Принять"), key="accept_cookies", type="primary", width="content")
            reject = st.button(tr("Отклонить"), key="reject_cookies", width="content")
            if st.button(tr("Политика и настройки"), key="banner_cookie_policy", type="tertiary", width="content"):
                show_cookie_policy()
        if accept or reject:
            st.session_state.pop("show_cookie_choices", None)
            if persistent_auth.is_enabled():
                st.session_state["cookie_action"] = {"action": "consent" if accept else "reject", "key": secrets.token_hex(12)}
            else:
                st.session_state["cookies_accepted"] = bool(accept)
            st.rerun()

def render_cookie_footer():
    with st.container(horizontal=True, horizontal_alignment="center", key="cookie_footer"):
        if st.button(tr("Конфиденциальность и cookie"), key="cookie_settings", width="content", type="tertiary"):
            show_cookie_policy()

# Старые URL-токены больше не принимаются.
if "session" in st.query_params:
    del st.query_params["session"]
session_token = st.session_state.get("session_token")
if not session_token and st.session_state.get("cookies_accepted") and not st.session_state.get("ignore_cookie"):
    session_token = st.context.cookies.get(persistent_auth.COOKIE_NAME)
if not isinstance(session_token, str):
    session_token = None

# Проверка сессии с привязкой к отпечатку устройства
valid_user = validate_session(session_token, client_fingerprint=client_fp, max_idle_seconds=1800) if session_token else None

if valid_user:
    st.session_state["user"] = valid_user
    st.session_state["session_token"] = session_token
else:
    if session_token:
        clear_private_session()
        st.session_state["ignore_cookie"] = True
        st.session_state["session_expired_notice"] = True
        st.query_params.clear()
    st.session_state["user"] = None

@st.fragment(run_every="1s")
def registration_delivery_status():
    if st.session_state.get("reg_email"):
        st.success(tr("Код отправлен на вашу почту. Проверьте входящие и папку «Спам»."))
    remaining = max(0, int(st.session_state.get("reg_resend_at", 0) - time.time() + 0.999))
    if remaining:
        st.caption(f"Повторная отправка кода через {remaining} сек.")
    elif st.session_state.get("reg_resend_at"):
        st.caption(tr("Можно запросить новый код кнопкой «Отправить код»."))


# Экран логина / регистрации
if not st.session_state.get("user"):
    render_language_selector()
    if "auth_page" not in st.session_state:
        st.session_state.auth_page = "login"

    with st.container(key="auth_screen"):
        # СТРАНИЦА ВХОДА
        if st.session_state.auth_page == "login":
            # Устанавливаем новый главный заголовок (подпись убрана)
            st.title(tr("🔐 Безопасный доступ к вашим расходам"))
            if st.session_state.get("session_expired_notice"):
                st.warning(tr("Сессия истекла. Войдите повторно."))
            if not persistent_auth.is_enabled():
                st.warning(tr("Сохранение входа отключено: приложение запущено без обработчика cookie. Перезапустите его командой python3 run_app.py."))
            if st.session_state.pop("registration_success", False):
                st.success(tr("Регистрация прошла успешно! Войдите с вашим email и паролем."))
                st.toast(tr("Вы успешно зарегистрировались!"), icon="✅")

            with st.form("login_form"):
                login_email = st.text_input("Email").strip().lower()
                password = st.text_input(tr("Пароль"), type="password")

                # Главная кнопка входа
                btn_login = st.form_submit_button(tr("Войти"), width="stretch", type="primary")

                # Размещаем кнопки регистрации и восстановления в 1 ряд прямо внутри формы
                col1, col2 = st.columns(2)
                with col1:
                    btn_reg = st.form_submit_button(tr("Регистрация"), key="registration_submit", width="stretch", type="primary")
                with col2:
                    btn_forgot = st.form_submit_button(tr("Забыли пароль?"), width="stretch", type="primary")

                # Обработка нажатий
                if btn_login:
                    if not login_email and not password:
                        st.error(tr("Введите email и пароль."))
                    elif not login_email:
                        st.error(tr("Введите email."))
                    elif not password:
                        st.error(tr("Введите пароль."))
                    else:
                        user = authenticate(login_email, password) if allow_auth_attempt("login", login_email, 10, 900) else None
                        new_token = create_user_session_if_password_unchanged(
                            user["id"], user["password_hash"], client_fingerprint=client_fp) if user else None
                        if new_token:
                            st.session_state.pop("session_expired_notice", None)
                            st.session_state["session_token"] = new_token
                            st.session_state["user"] = user
                            if persistent_auth.is_enabled() and st.session_state.get("cookies_accepted"):
                                st.session_state["cookie_action"] = {
                                    "action": "set", "ticket": persistent_auth.issue_ticket(new_token),
                                    "key": secrets.token_hex(12),
                                }
                            st.rerun()
                        else:
                            st.error(tr("Неверный email или пароль."))

                # Навигация срабатывает при нажатии на соответствующие submit-кнопки
                elif btn_reg:
                    st.session_state.auth_page = "register"
                    st.rerun()

                elif btn_forgot:
                    st.session_state.auth_page = "forgot"
                    st.rerun()

        # СТРАНИЦА РЕГИСТРАЦИИ
        elif st.session_state.auth_page == "register":
            st.title(tr("📝 Регистрация"))

            with st.form("registration_form", enter_to_submit=False):
                reg_name = st.text_input(tr("Ваше имя"))
                col_email, col_send = st.columns([2, 1], vertical_alignment="bottom")
                with col_email:
                    reg_email = st.text_input("Email").strip().lower()
                with col_send:
                    btn_send_code = st.form_submit_button(tr("Отправить код"), key="registration_send_code", width="stretch")
                conf_code = st.text_input(tr("Код из письма"), max_chars=6, placeholder=tr("6 цифр"))
                st.caption(tr("Получите код на email и введите его здесь. Код действует 15 минут."))
                reg_password = st.text_input(tr("Пароль"), type="password")
                reg_password_confirm = st.text_input(tr("Повторите пароль"), type="password")
                btn_register = st.form_submit_button(tr("Регистрация"), key="registration_submit", width="stretch", type="primary")
                btn_back = st.form_submit_button(tr("Назад ко входу"), width="stretch")

                if btn_back:
                    for key in ("reg_code", "reg_email", "reg_expires", "reg_attempts", "reg_data"):
                        st.session_state.pop(key, None)
                    st.session_state.auth_page = "login"
                    st.rerun()
                elif btn_send_code:
                    if not is_valid_email(reg_email):
                        st.error(tr("Введите корректный email."))
                    elif email_exists(reg_email):
                        st.error(tr("Этот email уже зарегистрирован. Войдите или восстановите пароль."))
                    elif time.time() < st.session_state.get("reg_resend_at", 0):
                        st.warning(tr("Подождите окончания таймера перед повторной отправкой."))
                    elif not allow_auth_attempt("registration_resend", reg_email, 1, 60):
                        st.warning(tr("Код уже запрашивали. Повторите отправку через минуту."))
                    elif not allow_auth_attempt("registration", reg_email, 3, 900):
                        st.error(tr("Слишком много запросов. Повторите через 15 минут."))
                    else:
                        code = generate_reset_code()
                        ok, msg = mailer.send_registration_email(reg_email, code, language=language())
                        if ok:
                            st.session_state.reg_code = code
                            st.session_state.reg_email = reg_email
                            st.session_state.reg_expires = time.time() + 900
                            st.session_state.reg_attempts = 0
                            st.session_state.reg_resend_at = time.time() + 60
                            st.toast(tr("Код подтверждения отправлен!"), icon="✉️")
                        else:
                            st.error(msg)
                elif btn_register:
                    if not reg_name.strip():
                        st.error(tr("Укажите ваше имя."))
                    elif not is_valid_email(reg_email):
                        st.error(tr("Введите корректный email."))
                    elif validate_password(reg_password):
                        st.error(validate_password(reg_password))
                    elif reg_password != reg_password_confirm:
                        st.error(tr("Пароли не совпадают."))
                    elif email_exists(reg_email):
                        st.error(tr("Этот email уже зарегистрирован. Войдите или восстановите пароль."))
                    elif not st.session_state.get("reg_code") or st.session_state.get("reg_email") != reg_email:
                        st.error(tr("Сначала получите код для указанного email."))
                    elif time.time() > st.session_state.get("reg_expires", 0) or st.session_state.get("reg_attempts", 0) >= 5:
                        st.error(tr("Код истёк или исчерпаны попытки. Запросите новый код."))
                    elif not conf_code.strip():
                        st.error(tr("Введите код из письма."))
                    else:
                        st.session_state.reg_attempts += 1
                        if not secrets.compare_digest(conf_code.strip().encode("utf-8"), st.session_state.reg_code.encode("utf-8")):
                            st.error(tr("Неверный код."))
                        else:
                            ok, msg = register_user(reg_name, reg_password, reg_email)
                            if ok:
                                for key in ("reg_code", "reg_email", "reg_expires", "reg_attempts", "reg_data"):
                                    st.session_state.pop(key, None)
                                st.session_state.registration_success = True
                                st.session_state.auth_page = "login"
                                st.rerun()
                            else:
                                st.error(msg)

            registration_delivery_status()

        # СТРАНИЦА ВОССТАНОВЛЕНИЯ ПАРОЛЯ
        elif st.session_state.auth_page == "forgot":
            st.title(tr("🔄 Восстановление пароля"))

            # Устанавливаем шаг по умолчанию
            if "forgot_step" not in st.session_state:
                st.session_state.forgot_step = 1

            # ШАГ 1: Ввод email и кода
            if st.session_state.forgot_step == 1:
                st.caption(tr("Шаг 1. Получите код на email и введите его ниже"))
                with st.form("request_reset_form"):

                    # Email и кнопка отправки в один ряд
                    col_email, col_send = st.columns([2, 1], vertical_alignment="bottom")
                    with col_email:
                        req_email = st.text_input("Email").strip().lower()
                    with col_send:
                        btn_send = st.form_submit_button(tr("Получить"), width="stretch", type="primary")

                    # Поле для ввода кода ниже
                    req_code = st.text_input(tr("Код из письма"))

                    # Кнопка Далее на всю ширину (Назад убрали из формы)
                    btn_next = st.form_submit_button(tr("Далее"), width="stretch", type="primary")

                    if btn_send:
                        if not req_email:
                            st.error(tr("Сначала введите email."))
                        elif not is_valid_email(req_email):
                            st.error(tr("Некорректный email."))
                        elif not allow_auth_attempt("reset_send", req_email, 3, 900):
                            st.error(tr("Слишком много запросов. Повторите через 15 минут."))
                        elif not mailer.is_configured():
                            st.error(tr("Отправка писем пока не настроена."))
                        else:
                            code = create_password_reset_code(req_email)
                            ok = True
                            if code:
                                ok, _ = mailer.send_password_reset_email(req_email, code, language=language())
                            if ok:
                                st.success(tr("Если адрес зарегистрирован, на него отправлен код восстановления."))
                            else:
                                st.error(tr("Не удалось отправить письмо. Попробуйте позже."))

                    elif btn_next:
                        if not req_email or not req_code:
                            st.error(tr("Заполните email и введите полученный код."))
                        else:
                            st.session_state.reset_email = req_email
                            st.session_state.reset_code = req_code
                            st.session_state.forgot_step = 2
                            st.rerun()

            # ШАГ 2: Ввод только новых паролей
            elif st.session_state.forgot_step == 2:
                st.caption(tr("Шаг 2. Придумайте новый пароль"))
                with st.form("confirm_reset_form"):
                    conf_new_pw = st.text_input(tr("Новый пароль"), type="password")
                    conf_new_pw2 = st.text_input(tr("Повторите пароль"), type="password")

                    col1, col2 = st.columns(2)
                    with col1:
                        btn_confirm = st.form_submit_button(tr("Сбросить пароль"), width="stretch", type="primary")
                    with col2:
                        btn_cancel = st.form_submit_button(tr("Отмена"), width="stretch", type="primary")

                    if btn_confirm:
                        if validate_password(conf_new_pw):
                            st.error(validate_password(conf_new_pw))
                        elif conf_new_pw != conf_new_pw2:
                            st.error(tr("Пароли не совпадают!"))
                        else:
                            # Функция db.py проверит сохраненный код и обновит пароль
                            ok, msg = reset_password_with_email_code(
                                st.session_state.reset_email,
                                st.session_state.reset_code,
                                conf_new_pw
                            )
                            if ok:
                                st.success(msg)
                                # Очистка временных данных и возврат ко входу
                                del st.session_state["forgot_step"]
                                del st.session_state["reset_email"]
                                del st.session_state["reset_code"]
                                st.session_state.auth_page = "login"
                                st.rerun()
                            else:
                                st.error("Ошибка: " + msg + " Возможно, код неверен или устарел.")

                    elif btn_cancel:
                        # Отмена и сброс состояния
                        del st.session_state["forgot_step"]
                        if "reset_email" in st.session_state: del st.session_state["reset_email"]
                        if "reset_code" in st.session_state: del st.session_state["reset_code"]
                        st.session_state.auth_page = "login"
                        st.rerun()
    render_cookie_footer()
    st.stop()

@st.fragment(run_every="30s")
def check_session_expiration():
    token = st.session_state.get("session_token")
    if token and not validate_session(token, client_fingerprint=client_fp, max_idle_seconds=1800, touch=False):
        clear_private_session()
        st.session_state["ignore_cookie"] = True
        st.session_state["session_expired_notice"] = True
        st.rerun(scope="app")


check_session_expiration()

# --- ТЕКУЩИЙ ПОЛЬЗОВАТЕЛЬ И ЕГО ИЗОЛИРОВАННАЯ ПАПКА ---
current_user = st.session_state["user"]
user_id = current_user["id"]

USER_UPLOAD_FOLDER = os.path.join(STORAGE_DIR, str(user_id))
os.makedirs(USER_UPLOAD_FOLDER, exist_ok=True)

# --- ЗАГРУЗКА ДАННЫХ ТЕКУЩЕГО ПОЛЬЗОВАТЕЛЯ ---
df_current = get_user_expenses(user_id)

# Шапка с приветствием и кнопкой выхода
with st.container(key="account_heading"):
    col_title, col_user_box = st.columns([7, 1.2], vertical_alignment="center")

with col_title:
    st.markdown('<div class="header-title">🧾 '+localized("Учет расходов и аналитика", "Expenses and analytics", "Gastos y análisis")+'</div>', unsafe_allow_html=True)

with col_user_box:
    render_language_selector()

with st.container(key="account_identity"):
    st.markdown(f'<div class="header-user">{localized("Привет", "Hello", "Hola")}, <b>{html.escape(current_user["name"])}</b></div>', unsafe_allow_html=True)
    with st.container(horizontal=True, horizontal_alignment="right", key="logout_alignment"):
        if st.button(tr("Выйти"), key="logout_btn", width="content", type="tertiary"):
            if session_token:
                destroy_session(session_token)
            st.query_params.clear()
            clear_private_session()
            st.session_state["ignore_cookie"] = True
            if persistent_auth.is_enabled():
                st.session_state["cookie_action"] = {"action": "clear", "key": secrets.token_hex(12)}
            st.rerun()

# Карточки в шапке
total_spent = df_current["Сумма (€)"].sum() if not df_current.empty else 0.0
count_items = len(df_current)

top_category_name = "—"
top_category_amount = "0.00 €"

if not df_current.empty:
    cat_totals = df_current.groupby("Категория")["Сумма (€)"].sum()
    if not cat_totals.empty:
        top_category_name = cat_totals.idxmax()
        top_category_amount = f"{cat_totals.max():,.2f} €".replace(',', ' ')

col_m1, col_m2, col_m3 = st.columns(3)
col_m1.metric(tr(tr("💰 Всего израсходовано")), f"{total_spent:,.2f} €".replace(',', ' '))
col_m2.metric(tr(tr("📄 Количество покупок")), str(count_items))
col_m3.metric(label=f"{tr('🔥 Топ трат')}: {tr(top_category_name)}", value=top_category_amount)

tab_table, tab_stats, tab_upload, tab_manual, tab_assistant = st.tabs([tr(label) for label in [
    "📊 Таблица",
    "📈 Сводка",
    "📸 Загрузить",
    "✏️ Вручную",
    "💬 Ассистент"
]])

def refresh_table_after_add():
    """Добавляет новые записи в редактор, сохраняя несохранённые правки."""
    key = f"expenses_snapshot_{user_id}"
    original = st.session_state.get(key)
    if original is not None and "edited_df" in globals():
        fresh = get_user_expenses(user_id)
        new_rows = fresh[~fresh["id"].isin(original["id"])]
        if new_rows.empty:
            return
        st.session_state[key] = pd.concat([new_rows.sort_values("id", ascending=False), original], ignore_index=True)
        st.session_state[f"expenses_draft_{user_id}"] = pd.concat([new_rows.sort_values("id", ascending=False), edited_df], ignore_index=True)
    else:
        st.session_state.pop(key, None)
    st.session_state.editor_revision = st.session_state.get("editor_revision", 0) + 1


# --- ВКЛАДКА 1: ТАБЛИЦА РАСХОДОВ ---
with tab_table:
    st.subheader(tr("Список расходов"))
    if not df_current.empty:
        snapshot_key = f"expenses_snapshot_{user_id}"
        if snapshot_key not in st.session_state:
            st.session_state[snapshot_key] = df_current.copy()
        if not st.session_state[snapshot_key].sort_values("id").reset_index(drop=True).equals(df_current.sort_values("id").reset_index(drop=True)):
            st.info(tr("Данные изменились. Чтобы увидеть новые записи, нажмите «Обновить таблицу». Несохранённые правки будут отменены."))
        display_df = st.session_state.get(f"expenses_draft_{user_id}", st.session_state[snapshot_key]).copy()
        display_df["Дата"] = pd.to_datetime(display_df["Дата"], errors="coerce").dt.date

        display_df["Категория"] = display_df["Категория"].map(tr)
        edited_df = st.data_editor(
            display_df,
            num_rows="dynamic",
            key=f"expenses_editor_{user_id}_{language()}_{st.session_state.get('editor_revision', 0)}",
            disabled=["id", "Файл"],
            width="stretch",
            column_config={
                "id": None,
                "Дата": st.column_config.DateColumn(tr("Дата"), format="YYYY-MM-DD"),
                "Организация": st.column_config.TextColumn(tr("Организация")),
                "Категория": st.column_config.TextColumn(tr("Категория")),
                "Файл": st.column_config.TextColumn(tr("Файл")),
                "Сумма (€)": st.column_config.NumberColumn(tr("Сумма (€)"), format="%.2f €")
            }
        )

        edited_df["Категория"] = edited_df["Категория"].map(canonical_category)
        col_btn_save, col_btn_refresh, col_btn_export = st.columns(3, vertical_alignment="top")

        with col_btn_save:
            if st.button(tr("💾 Сохранить"), width="stretch"):
                try:
                    sync_user_expenses(user_id, edited_df, st.session_state[snapshot_key])
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    st.session_state.pop(snapshot_key, None)
                    st.session_state.pop(f"expenses_draft_{user_id}", None)
                    st.session_state.editor_revision = st.session_state.get("editor_revision", 0) + 1
                    st.rerun()
        with col_btn_refresh:
            if st.button(tr("🔄 Обновить таблицу"), width="stretch", help=tr("Загрузить актуальные данные и отменить несохранённые правки")):
                st.session_state.pop(snapshot_key, None)
                st.session_state.pop(f"expenses_draft_{user_id}", None)
                st.session_state.editor_revision = st.session_state.get("editor_revision", 0) + 1
                st.rerun()

        with col_btn_export:
            excel_buffer = io.BytesIO()
            with pd.ExcelWriter(excel_buffer, engine='openpyxl') as writer:
                export_df = display_df.drop(columns=["id"])
                export_df = export_df.map(lambda value: "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value)
                export_df.to_excel(writer, index=False, sheet_name="Расходы")
            st.download_button(
                label=tr("📥 Скачать Excel (.xlsx)"),
                data=excel_buffer.getvalue(),
                file_name=f"Expenses_{current_user['username']}_{datetime.now().strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width="stretch"
            )
    else:
        st.info(tr("У вас пока нет сохраненных чеков. Загрузите первый чек во вкладке «Загрузить»!"))

# --- ВКЛАДКА 2: СВОДКА ПО МЕСЯЦАМ ---
with tab_stats:
    st.subheader(tr("Расходы по месяцам и категориям"))
    if not df_current.empty:
        stats_df = df_current.copy()
        stats_df["Месяц"] = pd.to_datetime(stats_df["Дата"], errors="coerce").dt.strftime("%Y-%m")
        stats_df["Месяц"] = stats_df["Месяц"].fillna("Без даты")

        col_gr1, col_gr2 = st.columns([1, 1])

        with col_gr1:
            st.markdown(tr("#### 📅 Итог по месяцам"))
            monthly_summary = stats_df.groupby("Месяц")["Сумма (€)"].agg(["sum", "count"]).reset_index()
            monthly_summary.columns = ["Месяц", "Сумма (€)", "Кол-во покупок"]
            monthly_summary = monthly_summary.sort_values(by="Месяц", ascending=False)

            st.dataframe(
                display_frame(monthly_summary),
                width="stretch",
                column_config={"Сумма (€)": st.column_config.NumberColumn(format="%.2f €")}
            )

        with col_gr2:
            st.markdown(tr("#### 🏷 Траты по категориям"))
            cat_summary = stats_df.groupby("Категория")["Сумма (€)"].sum().reset_index()
            cat_summary = cat_summary.sort_values(by="Сумма (€)", ascending=False)
            st.dataframe(
                display_frame(cat_summary),
                width="stretch",
                column_config={"Сумма (€)": st.column_config.NumberColumn(format="%.2f €")}
            )

        st.markdown(tr("#### 📊 График динамики трат по месяцам"))
        chart_data = stats_df.groupby("Месяц")["Сумма (€)"].sum()
        st.bar_chart(chart_data)
    else:
        st.info(tr("Недостаточно данных для построения сводки."))

# --- ВКЛАДКА 3: ЗАГРУЗКА ЧЕКОВ ---
with tab_upload:
    st.subheader(tr("Сканирование чека"))
    if not search_api_key():
        st.caption(tr("Интернет-поиск магазинов пока не подключён. Категории определяются по тексту чека."))

    if st.session_state.get("last_processed_results"):
        st.markdown(tr("##### 📋 Результаты последней обработки:"))
        for status_type, msg in st.session_state["last_processed_results"]:
            if status_type == "success":
                st.success(msg)
            elif status_type == "warning":
                st.warning(msg)
        st.markdown("---")

    uploaded_files = st.file_uploader(
        tr("Выберите или сфотографируйте чек"),
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=True
    )

    if "last_processed_results" not in st.session_state:
        st.session_state["last_processed_results"] = []

    pending_key = f"pending_receipts_{user_id}"
    pending_receipts = st.session_state.setdefault(pending_key, [])

    if uploaded_files:
        if st.button(tr("🚀 Обработать чеки"), width="stretch"):
            results_log = []
            progress = st.progress(0)

            for i, uploaded_file in enumerate(uploaded_files):
                stage = "подготовка файла"
                try:
                    prepared = prepare_receipt(
                        user_id, USER_UPLOAD_FOLDER, uploaded_file.getvalue(),
                        Path(uploaded_file.name).suffix.lower(),
                        pending_hashes=[item["file_hash"] for item in pending_receipts],
                    )
                    analysis = prepared.analysis
                    stage = "разбор текста чека"
                    receipt = analysis.receipt
                    if analysis.merchant_lookup_status == "found":
                        results_log.append(("success", f"Категория магазина {receipt.merchant} уточнена по интернет-поиску: {tr(receipt.category)}."))
                    elif analysis.merchant_lookup_status in ("ambiguous", "unavailable"):
                        results_log.append(("warning", f"Интернет-поиск не дал надёжного ответа для {receipt.merchant}. Категория по чеку: {tr(receipt.category)} — проверьте её."))
                    elif receipt.category:
                        results_log.append(("success", f"Категория магазина {receipt.merchant} определена: {tr(receipt.category)}."))
                    pending_receipts.append({
                        "id": secrets.token_hex(12), "filename": prepared.filename,
                        "path": prepared.path, "file_hash": prepared.file_hash, "receipt": receipt,
                        "prediction": prepared.prediction, "raw_ocr": analysis.raw_ocr,
                        "item_source": analysis.item_source,
                    })
                except ReceiptFileTooLargeError:
                    results_log.append(("warning", f"{uploaded_file.name}: файл больше 20 МБ."))
                except DuplicateReceiptFileError:
                    results_log.append(("warning", "Этот файл уже обработан."))
                except NoReceiptTextError:
                    results_log.append(("warning", f"{uploaded_file.name}: на изображении не удалось распознать текст. Попробуйте более чёткое фото чека."))
                except ReceiptPreparationError as exc:
                    stage = {"file": "подготовка файла", "ocr": "распознавание текста", "parse": "разбор текста чека"}[exc.stage]
                    results_log.append(("warning", f"{uploaded_file.name}: ошибка на этапе «{stage}» ({type(exc.__cause__).__name__}). Расход не сохранён."))
                except Exception as exc:
                    results_log.append(("warning", f"{uploaded_file.name}: ошибка на этапе «{stage}» ({type(exc).__name__}). Расход не сохранён."))
                finally:
                    progress.progress((i + 1) / len(uploaded_files))

            st.session_state["last_processed_results"] = results_log
            st.toast(tr("Обработка завершена. Проверьте результаты."))
            st.rerun()

    for pending in list(pending_receipts):
        receipt = pending["receipt"]
        prefix = f"pending_{pending['id']}"
        try:
            initial_date = datetime.strptime(receipt.date, "%Y-%m-%d").date() if receipt.date else None
        except ValueError:
            initial_date = None
        category = canonical_category(receipt.category) if receipt.category else None
        with st.expander("🔧 OCR debug", expanded=False):
            st.caption(pending["filename"])
            st.code(pending.get("raw_ocr", ""), language=None, wrap_lines=True)
        with st.form(prefix):
            st.caption(pending["filename"])
            confirmed_date = st.date_input(tr("Дата"), value=initial_date, key=prefix + "_date")
            merchant = st.text_input(tr("Организация"), value="" if receipt.merchant == "Не найдено" else (receipt.merchant or ""), key=prefix + "_merchant")
            category = st.selectbox(tr("Категория"), CANONICAL_CATEGORIES,
                                    index=CANONICAL_CATEGORIES.index(category) if category in CANONICAL_CATEGORIES else None,
                                    format_func=tr, key=prefix + "_category")
            amount = st.number_input(tr("Сумма (€)"), value=float(receipt.total or 0), step=0.01, key=prefix + "_amount")
            confirm = st.form_submit_button("Сохранить", key=prefix + "_save")
            cancel = st.form_submit_button("Удалить / Отменить", key=prefix + "_cancel")
        if cancel:
            cancel_receipt(user_id, pending["path"], pending["filename"])
            pending_receipts.remove(pending)
            st.rerun()
        if confirm:
            if not confirmed_date or not merchant.strip() or not category or not (0 < amount < float("inf")):
                st.warning("Укажите корректную дату, организацию, категорию и сумму больше нуля.")
                continue
            rec_date = confirmed_date.isoformat()
            merchant = merchant.strip()
            results_log = []
            try:
                confirmation = confirm_receipt(
                    user_id, pending["filename"], pending["file_hash"],
                    ReceiptResult(merchant=merchant, category=category, total=amount, date=rec_date),
                    prediction=pending["prediction"], item_source=pending.get("item_source"),
                )
            except Exception as exc:
                st.warning(f"Ошибка сохранения ({type(exc).__name__}). Расход не сохранён.")
                continue
            pending_receipts.remove(pending)
            if confirmation.duplicate_purchase:
                results_log.append(("warning", "Есть покупка с такими же реквизитами; новый файл сохранён как отдельный чек."))
            results_log.append(("success", f"✅ {rec_date} | {merchant} | {tr(category)} | {amount:.2f} €"))
            st.session_state["last_processed_results"] = results_log
            refresh_table_after_add()
            st.rerun()

# --- ВКЛАДКА 4: РУЧНОЙ ВВОД ---
with tab_manual:
    st.subheader(tr("Ручное добавление расхода"))
    manual_success = st.session_state.pop("manual_expense_success", None)
    if manual_success:
        st.success(manual_success)

    with st.form("manual_expense_form", clear_on_submit=True):
        col_d, col_org = st.columns([1, 2])
        with col_d:
            manual_date = st.date_input(tr("Дата расхода"), value=datetime.today())
        with col_org:
            manual_org = st.text_input(tr("Организация / Описание"), placeholder=tr("Например: Аренда, Метро, Mercadona"))

        col_c, col_a = st.columns([1.5, 1])
        with col_c:
            manual_cat = st.selectbox(tr("Категория"), CANONICAL_CATEGORIES, format_func=tr)
        with col_a:
            manual_amount = st.number_input(tr("Сумма (€)"), min_value=0.01, step=0.50, format="%.2f")

        confirm_duplicate = st.checkbox(tr("Это отдельная покупка, даже если магазин, дата и сумма совпадают"))
        submitted = st.form_submit_button(tr("➕ Добавить запись"), width="stretch")

        if submitted:
            if not manual_org.strip():
                st.error(tr("Укажите организацию или описание."))
            elif is_expense_duplicate(user_id, str(manual_date), manual_org.strip(), float(manual_amount)) and not confirm_duplicate:
                st.warning(tr("Такая покупка уже есть. Если это другая покупка, отметьте подтверждение выше."))
            else:
                file_tag = f"manual {manual_date.isoformat()}"
                add_expense(
                    user_id=user_id,
                    date=str(manual_date),
                    company=manual_org.strip(),
                    category=manual_cat,
                    amount=float(manual_amount),
                    filename=file_tag
                )
                refresh_table_after_add()
                st.session_state["manual_expense_success"] = (
                    f"Расход успешно добавлен: {manual_org.strip()} — {manual_amount:.2f} € "
                    f"за {manual_date.strftime('%d.%m.%Y')}. Таблица обновлена."
                )
                st.rerun()


with tab_assistant:
    render_assistant(user_id, current_user["name"], df_current)


render_cookie_footer()
