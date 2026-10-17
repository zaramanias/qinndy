// Display options mirror the backend whitelist; the server validates every save.
const currencyNames = <String, String>{
  'EUR': '€ Euro',
  'USD': r'$ US Dollar',
  'GBP': '£ British Pound',
  'CHF': 'Swiss Franc',
  'PLN': 'Polish Złoty',
  'SEK': 'Swedish Krona',
  'NOK': 'Norwegian Krone',
  'DKK': 'Danish Krone',
  'ISK': 'Icelandic Króna',
  'CZK': 'Czech Koruna',
  'HUF': 'Hungarian Forint',
  'RON': 'Romanian Leu',
  'ALL': 'Albanian Lek',
  'BAM': 'Convertible Mark',
  'MKD': 'Macedonian Denar',
  'RSD': 'Serbian Dinar',
  'MDL': 'Moldovan Leu',
  'UAH': 'Ukrainian Hryvnia',
  'BYN': 'Belarusian Ruble',
  'RUB': 'Russian Ruble',
  'TRY': 'Turkish Lira',
  'GEL': 'Georgian Lari',
  'AMD': 'Armenian Dram',
  'AZN': 'Azerbaijani Manat',
};
String currencyLabel(String? code) =>
    code == null ? 'Не выбрана' : '$code — ${currencyNames[code] ?? code}';
