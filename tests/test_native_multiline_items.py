"""Invented stacked item tables; no private exports or merchant-specific fixtures."""
import copy
import re
from decimal import Decimal

import pytest

from assistant_foundation.geometry_columns import multiline_detail
from assistant_foundation.verification import verify
from ocr_layout import ReceiptLines
from receipt_items import extract_receipt_items, _HEADER, _normal
from tests.test_stage10_1_evidence import evidence_db, reader


def fixture(quantity=None, price='1,25', amount='1,25'):
    observations = []

    def obs(text, x, y, width, positions=None):
        index = len(observations)
        tokens = []
        for n, m in enumerate(re.finditer(r'\S+', text)):
            tx, tw = positions[n] if positions else (x, width)
            tokens.append(dict(text=m[0], span=list(m.span()), x=tx, y=y, width=tw, height=.02))
        observations.append(dict(source_index=index, raw_text=text, text=text,
                                 x=x, y=y, width=width, height=.02, tokens=tokens))
        return index

    header = 'Artículo Cantidad PVP Importe Total'
    h = obs(header, .1, .85, .8, [(.1,.1),(.28,.09),(.5,.07),(.7,.09),(.82,.08)])
    title = 'Tarjetas inventadas AZUL'
    d = obs(title, .1, .7, .5, [(.1,.12),(.24,.14),(.4,.1)])
    row = [obs('12345678', .1, .675, .11)]
    if quantity is not None:
        row.append(obs(str(quantity), .3, .675, .02))
    row += [obs(price, .5, .675, .06), obs(amount, .83, .675, .06)]
    detail = '12345678 ' + (f'{quantity} ' if quantity is not None else '') + price + ' ' + amount
    return ReceiptLines([header, title, detail, 'TOTAL 9,99 EUR'],
                        geometry=dict(coordinates='normalized-bottom-left', warnings=[],
                                      observations=observations, line_sources=[[h],[d],row,[]]))


def merged(extraction):
    return [i for i in extraction.items if len(i.source_lines) == 2]


@pytest.mark.parametrize('header', ['Articulo Cantidad PVP Importe Total',
                                   'Artículo Cantidad Precio Importe',
                                   'Articulo Cantidad Importe'])
def test_bounded_header_positive(header):
    assert _HEADER.search(_normal(header))
    ex = extract_receipt_items([header, 'PAPER WITHOUT PRICE', 'TOTAL 1,00'])
    assert ex.items[0].ambiguities == ['missing_amount']


@pytest.mark.parametrize('header', ['Articulo', 'Articulo para regalo', 'Texto articulo cualquiera'])
def test_single_article_word_is_not_header(header):
    assert not _HEADER.search(_normal(header))
    assert not extract_receipt_items([header, 'PAPER WITHOUT PRICE', 'TOTAL 1,00']).items


@pytest.mark.parametrize('word', ['Tarjetas', 'Tarjetazo', 'Tarjetera'])
def test_product_word_is_not_payment_prefix(word):
    ex = extract_receipt_items(['ARTICULOS', f'{word} AZUL 1,25', 'TOTAL 1,25'])
    assert len(ex.items) == 1 and ex.items[0].amount == Decimal('1.25')


@pytest.mark.parametrize('boundary', ['Tarjeta', 'Tarjeta VISA', 'Tarjeta bancaria'])
def test_existing_payment_boundaries_still_stop(boundary):
    ex = extract_receipt_items(['ARTICULOS', 'PAPER 1,25', boundary, 'FAKE 9,99'])
    assert [i.name for i in ex.items] == ['PAPER']


def test_multiline_retains_sources_and_never_infers_quantity():
    lines = fixture()
    original = copy.deepcopy(lines)
    ex = extract_receipt_items(lines, '9.99')
    assert len(ex.items) == 1
    item = ex.items[0]
    assert item.name == lines[1]
    assert item.amount == Decimal('1.25') and item.quantity is None
    assert item.source_lines == [1,2] and item.raw_text == lines[1] + '\n' + lines[2]
    proof = ex.structural_evidence[0]['evidence']
    assert proof['article_code'] == '12345678'
    assert proof['purchase_quantity'] is None
    assert proof['native']['article']['text'] == '12345678'
    parsed = verify(item, ex, lines)
    assert parsed['verification']['purchase_quantity']['status'] == 'unknown'
    assert parsed['purchase_quantity'] is None
    assert not parsed['eligibility']['purchased_units']
    assert not parsed['eligibility']['spend']  # Assembly alone grants no VERIFIED authority.
    assert lines == original and lines.geometry == original.geometry


def test_explicit_quantity_only_validates_printed_arithmetic():
    lines = fixture(quantity=2, price='1,25', amount='2,50')
    ex = extract_receipt_items(lines, '999')
    assert merged(ex)[0].quantity == 2
    assert merged(ex)[0].amount == Decimal('2.50')
    bad = fixture(quantity=2)
    assert multiline_detail(bad, 2) is None
    assert not merged(extract_receipt_items(bad, '1.25'))


def test_previous_unpriced_coded_product_does_not_take_next_price():
    lines = fixture()
    index = len(lines.geometry['observations'])
    text = '87654321 INCOMPLETE'
    lines.insert(1, text)
    lines.geometry['line_sources'].insert(1, [index])
    lines.geometry['observations'].append(dict(source_index=index, raw_text=text, text=text,
                                               x=.1,y=.78,width=.3,height=.02,tokens=[]))
    ex = extract_receipt_items(lines, '9.99')
    assert len(ex.items) == 2
    assert ex.items[0].amount is None and ex.items[0].quantity is None
    assert ex.items[1].source_lines == [2,3]
    assert ex.items[1].amount == Decimal('1.25') and ex.items[1].quantity is None


@pytest.mark.parametrize('change', ['geometry', 'warning', 'span', 'far', 'header',
                                   'two_descriptions', 'two_details', 'payment', 'blank', 'straddle', 'shared_source'])
def test_ambiguous_or_interrupted_multiline_abstains(change):
    lines = fixture()
    if change == 'geometry':
        lines.geometry = None
    elif change == 'warning':
        lines.geometry['warnings'] = ['incomplete']
    elif change == 'span':
        lines.geometry['observations'][3]['tokens'][0]['span'] = [1,4]
    elif change == 'far':
        lines.geometry['observations'][1]['y'] = .8
    elif change == 'header':
        lines.geometry['observations'][0]['tokens'][2]['text'] = 'UNKNOWN'
    elif change in ('two_descriptions', 'payment', 'blank'):
        text = {'two_descriptions':'OTHER DESCRIPTION', 'payment':'Tarjeta VISA', 'blank':''}[change]
        lines.insert(2, text)
        lines.geometry['line_sources'].insert(2, [])
    elif change == 'two_details':
        lines.insert(3, lines[2])
        lines.geometry['line_sources'].insert(3, [])
    elif change == 'shared_source':
        lines.geometry['line_sources'][-1] = [2]
    else:
        lines.geometry['observations'][3]['tokens'][0].update(x=.68,width=.08)
    assert not merged(extract_receipt_items(lines, '9.99'))


def test_new_writer_chain_readable_without_reinterpreting_history(evidence_db, reader):
    item = reader.list_items(1).rows[0]
    assert item.provenance.integrity == 'BOUND'
    assert item.monetary.spend_eligible
