"""Explicit receipt metadata; retain source separately, never infer product identity."""
import re

def service_kind(text):
    text=text.strip().casefold()
    patterns={
      'total':r'^(?:(?:tomar|grand|importe|итого|к оплате)\s+)?(?:sub\s*total|total|tot\b|итого|всего|к оплате)\b',
      'tax':r'^(?:\d+(?:[.,]\d+)?\s*%\s*)?(?:iva|vat|tax|ндс|налог|base\s*(?:%?\s*iva|imponible)|imponible\s+iva)\b',
      'payment':r'^(?:forma de pago|payment|tender|cash|change|cambio|dinero de cambio|efectivo|contado|tarjeta|visa|mastercard|оплата|сдача)\b',
      'discount':r'^(?:desc[.]?|descuento|discount|dto[.]?|скидка|saldo descontado)(?:\s|$)',
      'reference':r'^(?:socio[- ]cliente|loyalty|card number|referencia|reference|n[.º ]*documento|cif|nif|ticket|factura|кассир|номер чека)\b',
      'footer':r'^(?:gracias|thank you|спасибо|detalles de iva|numero de articulos)\b',
    }
    return next((kind for kind,pattern in patterns.items() if re.search(pattern,text)),None)
