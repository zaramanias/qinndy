const labels: Record<string, string> = {
  "groceries": "Продукты / Супермаркет",
  "restaurants": "Кафе / Бары / Рестораны",
  "beauty": "Красота / Уход",
  "sports": "Спорт",
  "books": "Книги / Канцелярия",
  "home": "Товары для дома",
  "clothing": "Одежда",
  "transport": "Транспорт / Авто",
  "housing": "Жилье / Коммуналка",
  "subscriptions": "Подписки / Связь",
  "travel": "Путешествия",
  "education": "Образование",
  "school": "Школа",
  "child": "Ребенок",
  "gifts": "Подарки",
  "work": "Работа",
  "health": "Здоровье",
  "other": "Разное",
  "pets": "Домашние питомцы",
  "electronics": "Электроника"
}
export const categoryLabel = (id: string) => labels[id] ?? id
