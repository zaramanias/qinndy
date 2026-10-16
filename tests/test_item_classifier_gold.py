"""Independent confirmed annotations; no store/price arguments or gold rewrites."""
import json
from pathlib import Path

import pytest
from item_classifier import classify_item

@pytest.mark.parametrize('name,kind,category',[
    ('rotuladores permanentes','stationery',None),
    ('BLS. 2 GRAFITO H.B.','stationery',None),
    ('grafito hb','stationery',None),
    ('BOLSAS TROQUELADAS GRANDES','packaging',None),
    ('funda office A5','stationery',None),
    ('PAPEL IMPRESORA A4','stationery',None),
    ('PICADA DE ANGUS','food','groceries'),
    ('BONITO EN ACEITE OLIVA','food','groceries'),
    ('salsa al pesto','food','groceries'),
    ('SALSA PESTO','food','groceries'),
    ('D. SIMÓN CARIBE','food','groceries'),
    ('DON SIMON CARIBE','food','groceries'),
    ('panecillos blancos','food','groceries'),
    ('PANEC BLANCO','food','groceries'),
    ('LONGANIZAS','food','groceries'),
    ('PEPINILLO AGRIDULCE','food','groceries'),
    ('ESPAGUETIS','food','groceries'),
])
def test_spelling_and_common_variants(name,kind,category):
    c=classify_item(name)
    assert (c.product_type,c.category_id)==(kind,category)
    assert c.matched_terms


@pytest.mark.parametrize('name',[
    '4007817088234','12345 3.49','HB','GRAFITO','GRAFITO INDUSTRIAL',
    'FUNDAS','FUNDAS MOVIL','OFFICE','BONITO','BONITO COLOR','PICADA',
    'CARIBE','D.SIMON','MUSICA BASIC 6 ADDIT','BOLSA PEQ','CAJA 20',
    'XROTULADORES','ROTULADORES123','PEPINILLOSXYZ','LONGANIZADOR',
    'GRAFITO HBA','FUNDAS OFFICEX','BOLSA TROQUELADAX',
    'BONITO ACEITEX','PANEC BLANCOXYZ','D.SIMON CARIBEX',
])
def test_similar_or_ambiguous_names_abstain(name):
    c=classify_item(name)
    assert c.product_type is None and c.category_id is None


@pytest.mark.parametrize('name',['BOLSA REGALO','BOLSA TROQUELADA','ROTULADORES','GRAFITO HB','FUNDAS OFFICE','JUGUETE'])
def test_type_never_invents_purchase_purpose(name):
    c=classify_item(name)
    assert c.product_type is not None and c.category_id is None


def test_conflicting_types_still_abstain():
    c=classify_item('ROTULADORES SPAGHETTI')
    assert c.product_type is None and c.category_id is None
    assert c.reason=='conflicting_product_types'
