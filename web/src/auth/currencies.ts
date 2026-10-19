// Display options mirror backend SUPPORTED_CURRENCIES; backend validates saves.
export const currencies = {
  EUR: '€ Euro', USD: '$ US Dollar', GBP: '£ British Pound', CHF: 'Swiss Franc',
  PLN: 'Polish Złoty', SEK: 'Swedish Krona', NOK: 'Norwegian Krone', DKK: 'Danish Krone',
  ISK: 'Icelandic Króna', CZK: 'Czech Koruna', HUF: 'Hungarian Forint', RON: 'Romanian Leu',
  ALL: 'Albanian Lek', BAM: 'Convertible Mark', MKD: 'Macedonian Denar', RSD: 'Serbian Dinar',
  MDL: 'Moldovan Leu', UAH: 'Ukrainian Hryvnia', BYN: 'Belarusian Ruble', RUB: 'Russian Ruble',
  TRY: 'Turkish Lira', GEL: 'Georgian Lari', AMD: 'Armenian Dram', AZN: 'Azerbaijani Manat',
} as const
export const currencyLabel = (code: string | null) => code === null ? 'Не выбрана' : `${code} — ${currencies[code as keyof typeof currencies] ?? code}`

// Presentation only: ISO codes remain the account/expense authority.
const currencySymbols: Partial<Record<keyof typeof currencies, string>> = {
  EUR: '€', USD: '$', GBP: '£', PLN: 'zł', UAH: '₴', RUB: '₽',
  TRY: '₺', GEL: '₾', AMD: '֏', AZN: '₼',
}
export const currencyDisplay = (code: string | null) => {
  if (code === null || !Object.hasOwn(currencies, code)) return '—'
  return currencySymbols[code as keyof typeof currencies] ?? code
}
