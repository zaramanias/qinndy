"""Existing category signals; priority preserves the original rule order."""
RULES = (
    (0, r'\bestacion\s+de\s+servicio(?:\s|$)', 'transport'),
    (0, '\\b(?:itv|inspeccion tecnica|inspeccio tecnica|(?<!excepto de )(?<!excepto )vehiculos|taller mecanico|neumaticos)\\b', 'transport'),
    (1, '\\b(?:restaurante|cafeteria|cerveceria)\\b', 'restaurants'),
    (2, '\\b(?:supermercado|alimentacion|carniceria|fruteria|panaderia)\\b', 'groceries'),
    (3, '\\b(?:farmacia|perfumeria|drogueria|cosmetica|maquillaje|belleza)\\b', 'beauty'),
    (4, '\\b(?:libreria|papeleria)\\b', 'books'),
    (5, '\\b(?:prendas\\s+de\\s+vestir|confecciones)\\b', 'clothing'),
    (6, '\\b(?:moda|ropa|zapateria)\\b', 'clothing'),
    (7, '\\b(?:ferreteria|bricolaje|decoracion|menaje|muebles|multiprecio)\\b', 'home'),
    (8, '\\b(?:transportes)\\b', 'transport'),
)

# Existing negative sector context, applied only by search matching.
EXCLUDED_CONTEXTS = ('\\bexcepto\\s+(?:de\\s+)?vehiculos\\s+de\\s+motor(?:\\s+y\\s+motocicletas)?\\b',)

# Initials are ambiguous outside an explicitly Spanish language context.
LOCALE_RULES = (
    (0, r'^\s*e(?:\.\s*|\s+)s\.?\s+\S', 'transport'),
)
