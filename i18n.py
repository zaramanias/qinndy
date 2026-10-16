"""UI translations; stored categories and database keys remain unchanged."""
from categories import CANONICAL_CATEGORIES, CATEGORY_LABELS_RU, LEGACY_CATEGORY_ALIASES, normalize_category

TRANSLATIONS = {}

def add(ru, en, es):
    TRANSLATIONS[ru] = {'ru': ru, 'en': en, 'es': es}


def language():
    import streamlit as st
    value = st.session_state.get('ui_language', 'ru')
    return value if value in ('ru', 'en', 'es') else 'ru'


def tr(text):
    return TRANSLATIONS.get(text, {}).get(language(), text)


def localized(ru, en, es):
    return {'ru': ru, 'en': en, 'es': es}[language()]


for line in '''Пароль|Password|Contraseña
Ваше имя|Your name|Tu nombre
Повторите пароль|Confirm password|Repetir contraseña
Новый пароль|New password|Nueva contraseña
Войти|Sign in|Iniciar sesión
Выйти|Sign out|Cerrar sesión
Регистрация|Register|Registrarse
Забыли пароль?|Forgot password?|¿Olvidaste tu contraseña?
Отправить код|Send code|Enviar código
Код из письма|Email code|Código del correo
6 цифр|6 digits|6 dígitos
Назад ко входу|Back to sign in|Volver al inicio de sesión
Принять|Accept|Aceptar
Отклонить|Reject|Rechazar
Политика и настройки|Policy and settings|Política y ajustes
Конфиденциальность и cookie|Privacy and cookies|Privacidad y cookies
Изменить выбор cookie|Change cookie preferences|Cambiar preferencias de cookies
Финансовый помощник|Expense assistant|Asistente de gastos
Очистить переписку|Clear conversation|Borrar conversación
Список расходов|Expenses|Lista de gastos
Расходы по месяцам и категориям|Expenses by month and category|Gastos por mes y categoría
Сканирование чека|Scan receipts|Escanear recibos
Ручное добавление расхода|Add an expense manually|Añadir un gasto manualmente
Дата расхода|Expense date|Fecha del gasto
Организация / Описание|Merchant / Description|Comercio / Descripción
Например: Аренда, Метро, Mercadona|For example: Rent, Metro, Mercadona|Por ejemplo: Alquiler, Metro, Mercadona
Категория|Category|Categoría
Дата|Date|Fecha
Организация|Merchant|Comercio
Сумма (€)|Amount (€)|Importe (€)
Файл|File|Archivo
Продукты / Супермаркет|Groceries / Supermarket|Alimentación / Supermercado
Кафе и рестораны|Cafés and restaurants|Cafeterías y restaurantes
Красота и уход|Beauty and personal care|Belleza y cuidado personal
Спорт|Sports|Deporte
Книги и канцелярия|Books and stationery|Libros y papelería
Товары для дома|Household goods|Artículos para el hogar
Универмаг / Одежда|Department store / Clothing|Grandes almacenes / Ropa
Транспорт и авто|Transport and car|Transporte y coche
Жилье и коммуналка|Housing and utilities|Vivienda y suministros
Подписки и связь|Subscriptions and telecom|Suscripciones y telecomunicaciones
Путешествия|Travel|Viajes
Образование|Education|Educación
Школа|School|Escuela
Ребенок|Child|Niño
Подарки|Gifts|Regalos
Работа|Work|Trabajo
Здоровье|Health|Salud
Разное|Other|Otros
Фото нет — данные были введены вручную.|No photo — this expense was entered manually.|No hay foto: los datos se introdujeron manualmente.
Фото чека недоступно.|Receipt photo unavailable.|Foto del recibo no disponible.
Найденные покупки (до 50 последних)|Matching purchases (up to 50 most recent)|Compras encontradas (hasta las 50 más recientes)
Ищу нужные расходы и готовлю ответ…|Finding expenses and preparing your answer…|Buscando gastos y preparando la respuesta…
Спросите о своих расходах · Переписка хранится до выхода из аккаунта|Ask about your expenses · Conversation is kept until sign-out|Pregunta sobre tus gastos · La conversación se guarda hasta cerrar sesión
Введите email и пароль.|Enter your email and password.|Introduce tu correo y contraseña.
Введите email.|Enter your email.|Introduce tu correo.
Введите пароль.|Enter your password.|Introduce tu contraseña.
Неверный email или пароль.|Incorrect email or password.|Correo o contraseña incorrectos.
Введите корректный email.|Enter a valid email.|Introduce un correo válido.
Укажите ваше имя.|Enter your name.|Introduce tu nombre.
Пароли не совпадают.|Passwords do not match.|Las contraseñas no coinciden.
Пароли не совпадают!|Passwords do not match!|¡Las contraseñas no coinciden!
Неверный код.|Incorrect code.|Código incorrecto.
Введите код из письма.|Enter the code from your email.|Introduce el código del correo.
Сессия истекла. Войдите повторно.|Your session has expired. Please sign in again.|Tu sesión ha caducado. Vuelve a iniciar sesión.
Регистрация прошла успешно! Войдите с вашим email и паролем.|Registration successful! Sign in with your email and password.|¡Registro completado! Inicia sesión con tu correo y contraseña.
Этот email уже зарегистрирован. Войдите или восстановите пароль.|This email is already registered. Sign in or reset your password.|Este correo ya está registrado. Inicia sesión o recupera tu contraseña.
Код отправлен на вашу почту. Проверьте входящие и папку «Спам».|Code sent. Check your inbox and spam folder.|Código enviado. Revisa la bandeja de entrada y el correo no deseado.
Получите код на email и введите его здесь. Код действует 15 минут.|Request an email code and enter it here. It is valid for 15 minutes.|Solicita el código por correo e introdúcelo aquí. Es válido durante 15 minutos.
Слишком много запросов. Повторите через 15 минут.|Too many requests. Try again in 15 minutes.|Demasiadas solicitudes. Inténtalo de nuevo en 15 minutos.
Укажите организацию или описание.|Enter a merchant or description.|Introduce un comercio o una descripción.
Это отдельная покупка, даже если магазин, дата и сумма совпадают|This is a separate purchase even if merchant, date and amount match|Es una compra distinta aunque coincidan el comercio, la fecha y el importe
Недостаточно данных для построения сводки.|Not enough data for a summary.|No hay suficientes datos para el resumen.
Сначала получите код для указанного email.|First request a code for this email.|Primero solicita un código para este correo.
Код истёк или исчерпаны попытки. Запросите новый код.|Code expired or too many attempts. Request a new code.|El código ha caducado o se agotaron los intentos. Solicita uno nuevo.
Подождите окончания таймера перед повторной отправкой.|Wait for the countdown before requesting another code.|Espera a que termine la cuenta atrás antes de solicitar otro código.
Код уже запрашивали. Повторите отправку через минуту.|A code was already requested. Try again in a minute.|Ya se solicitó un código. Inténtalo de nuevo en un minuto.
Восстановление пароля|Password recovery|Recuperar contraseña'''.splitlines():
    add(*line.split('|'))
for prefix, ru, en, es in [
 ('🔐 ', 'Безопасный доступ к вашим расходам','Secure access to your expenses','Acceso seguro a tus gastos'),
 ('📝 ', 'Регистрация','Register','Registrarse'), ('🔄 ', 'Восстановление пароля','Password recovery','Recuperar contraseña'),
 ('📊 ', 'Таблица','Table','Tabla'), ('📈 ', 'Сводка','Summary','Resumen'),
 ('📸 ', 'Загрузить','Upload','Subir'), ('✏️ ', 'Вручную','Manual entry','Entrada manual'),
 ('💬 ', 'Ассистент','Assistant','Asistente'), ('💾 ', 'Сохранить','Save','Guardar'),
 ('🔄', 'Обновить таблицу','Refresh table','Actualizar tabla'),
 ('📥 ', 'Скачать Excel (.xlsx)','Download Excel (.xlsx)','Descargar Excel (.xlsx)'),
 ('🚀 ', 'Обработать чеки','Process receipts','Procesar recibos'),
 ('➕ ', 'Добавить запись','Add expense','Añadir gasto')]:
    add(prefix+ru,prefix+en,prefix+es)

for row in [
('💰 Всего израсходовано','💰 Total spent','💰 Total gastado'),
('📄 Количество покупок','📄 Purchases','📄 Compras'),
('🔥 Топ трат','🔥 Top spending','🔥 Mayor gasto'),
('#### 📅 Итог по месяцам','#### 📅 Monthly totals','#### 📅 Totales mensuales'),
('#### 🏷 Траты по категориям','#### 🏷 Spending by category','#### 🏷 Gastos por categoría'),
('#### 📊 График динамики трат по месяцам','#### 📊 Monthly spending trend','#### 📊 Evolución mensual'),
('Месяц','Month','Mes'),('Кол-во покупок','Purchases','Compras'),
('##### 📋 Результаты последней обработки:','##### 📋 Latest results:','##### 📋 Últimos resultados:'),
('Все сохранённые расходы','All saved expenses','Todos los gastos guardados')]:
    add(*row)


# Retain reverse mappings for historical translated category labels only.
_LEGACY_CATEGORY_TRANSLATIONS = {
    old: dict(TRANSLATIONS[old]) for old in LEGACY_CATEGORY_ALIASES if old in TRANSLATIONS
}
CATEGORY_TRANSLATIONS = {}
CATEGORY_TRANSLATIONS['groceries'] = {'ru': 'Продукты / Супермаркет', 'en': 'Groceries / Supermarket', 'es': 'Alimentación / Supermercado'}
CATEGORY_TRANSLATIONS['restaurants'] = {'ru': 'Кафе / Бары / Рестораны', 'en': 'Cafés / Bars / Restaurants', 'es': 'Cafeterías / Bares / Restaurantes'}
CATEGORY_TRANSLATIONS['beauty'] = {'ru': 'Красота / Уход', 'en': 'Beauty and personal care', 'es': 'Belleza y cuidado personal'}
CATEGORY_TRANSLATIONS['sports'] = {'ru': 'Спорт', 'en': 'Sports', 'es': 'Deporte'}
CATEGORY_TRANSLATIONS['books'] = {'ru': 'Книги / Канцелярия', 'en': 'Books and stationery', 'es': 'Libros y papelería'}
CATEGORY_TRANSLATIONS['home'] = {'ru': 'Товары для дома', 'en': 'Household goods', 'es': 'Artículos para el hogar'}
CATEGORY_TRANSLATIONS['clothing'] = {'ru': 'Одежда', 'en': 'Clothing', 'es': 'Ropa'}
CATEGORY_TRANSLATIONS['transport'] = {'ru': 'Транспорт / Авто', 'en': 'Transport and car', 'es': 'Transporte y coche'}
CATEGORY_TRANSLATIONS['housing'] = {'ru': 'Жилье / Коммуналка', 'en': 'Housing and utilities', 'es': 'Vivienda y suministros'}
CATEGORY_TRANSLATIONS['subscriptions'] = {'ru': 'Подписки / Связь', 'en': 'Subscriptions and telecom', 'es': 'Suscripciones y telecomunicaciones'}
CATEGORY_TRANSLATIONS['travel'] = {'ru': 'Путешествия', 'en': 'Travel', 'es': 'Viajes'}
CATEGORY_TRANSLATIONS['education'] = {'ru': 'Образование', 'en': 'Education', 'es': 'Educación'}
CATEGORY_TRANSLATIONS['school'] = {'ru': 'Школа', 'en': 'School', 'es': 'Escuela'}
CATEGORY_TRANSLATIONS['child'] = {'ru': 'Ребенок', 'en': 'Child', 'es': 'Niño'}
CATEGORY_TRANSLATIONS['gifts'] = {'ru': 'Подарки', 'en': 'Gifts', 'es': 'Regalos'}
CATEGORY_TRANSLATIONS['work'] = {'ru': 'Работа', 'en': 'Work', 'es': 'Trabajo'}
CATEGORY_TRANSLATIONS['health'] = {'ru': 'Здоровье', 'en': 'Health', 'es': 'Salud'}
CATEGORY_TRANSLATIONS['other'] = {'ru': 'Разное', 'en': 'Other', 'es': 'Otros'}
CATEGORY_TRANSLATIONS['pets'] = {'ru': 'Домашние питомцы', 'en': 'Pets', 'es': 'Mascotas'}
CATEGORY_TRANSLATIONS['electronics'] = {'ru': 'Электроника', 'en': 'Electronics', 'es': 'Electrónica'}
TRANSLATIONS.update(CATEGORY_TRANSLATIONS)
for category, label in CATEGORY_LABELS_RU.items():
    TRANSLATIONS[label] = CATEGORY_TRANSLATIONS[category]
for old, category in LEGACY_CATEGORY_ALIASES.items():
    TRANSLATIONS[old] = CATEGORY_TRANSLATIONS[category]


def canonical_category(value):
    for category, translations in CATEGORY_TRANSLATIONS.items():
        if value in translations.values():
            return category
    for old, translations in _LEGACY_CATEGORY_TRANSLATIONS.items():
        if value in translations.values():
            return LEGACY_CATEGORY_ALIASES[old]
    return normalize_category(value)


def display_frame(frame):
    result = frame.copy()
    if 'Категория' in result:
        result['Категория'] = result['Категория'].map(tr)
    return result.rename(columns=tr)

add('Например: «Какая категория самая большая?» или «Объясни расходы по месяцам». Укажите период в вопросе. Без периода учитываются все сохранённые расходы.',
    'For example: “Which category has the highest spending?” or “Explain my monthly expenses”. Specify a period in your question. Without a period, all saved expenses are included.',
    'Por ejemplo: «¿En qué categoría gasto más?» o «Explica mis gastos por mes». Indica el periodo en tu pregunta. Sin periodo, se incluyen todos los gastos guardados.')
