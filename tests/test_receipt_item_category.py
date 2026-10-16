from decimal import Decimal as D
import pytest
from receipt_item_category import propose_item_category


def proposal(groceries, clothing, total='100', complete=False):
    return propose_item_category({'groceries': D(groceries), 'clothing': D(clothing)},
                                 D(total), all_items_reliable=complete)


def test_requested_partial_example():
    r = proposal('45', '15')
    assert r.category == 'groceries' and r.provisional
    assert r.recognized_total == 60 and r.unknown_total == 40
    assert r.leading_category_total == 45


@pytest.mark.parametrize('g,c,reason', [
    ('40', '10', 'recognized_not_above_unknown'),  # 50 == 50; other two pass? third fails too
    ('39', '10', 'recognized_not_above_unknown'),
    ('48', '32', 'leader_not_above_sixty_percent'),  # exactly 60%, others pass
    ('47.99', '32.01', 'leader_not_above_sixty_percent'),
    ('40', '20', 'leader_not_above_unknown'),  # 60 > 40, 2/3 > .60, 40 == 40
    ('39', '21', 'leader_not_above_unknown'),
])
def test_each_required_condition_and_equality(g, c, reason):
    r = proposal(g, c)
    assert r.category is None and not r.provisional and r.reason == reason


@pytest.mark.parametrize('g,c', [('48.01', '31.99'), ('40.01', '19.99'), ('50.01', '0')])
def test_just_above_boundaries(g, c):
    assert proposal(g, c).category == 'groceries'


@pytest.mark.parametrize('g,c,expected', [('60', '40', None), ('59.99', '40.01', None),
                                        ('60.01', '39.99', 'groceries')])
def test_complete_strict_full_total_majority(g, c, expected):
    r = proposal(g, c, complete=True)
    assert r.category == expected and not r.provisional


def test_complete_claim_requires_reconciliation():
    assert proposal('70', '20', complete=True).reason == 'complete_items_do_not_reconcile'


def test_zero_residual_does_not_imply_reliability():
    assert proposal('70', '30').provisional
    assert not proposal('70', '30', complete=True).provisional


def test_net_discounts_counted_once():
    # Grocery gross 65 minus its discount 5 = 60; clothing 40. Receipt net 100.
    # Subtracting the discount again from denominator would falsely exceed 60%.
    r = proposal(str(D('65') - D('5')), '40', complete=True)
    assert r.recognized_total == 100 and r.unknown_total == 0 and r.category is None
    # Partial example: grocery gross 50 - 5; unknown is net residual, no extra discount bucket.
    r = proposal(str(D('50') - D('5')), '15')
    assert r.category == 'groceries' and r.unknown_total == 40


@pytest.mark.parametrize('total', ['0', '-1'])
def test_nonpositive_receipt_falls_back(total):
    assert proposal('0', '0', total).category is None


def test_overcount_and_negative_category_fall_back():
    assert proposal('100', '5').reason == 'recognized_exceeds_receipt'
    assert proposal('100', '-5').category is None


def test_empty_and_tie():
    assert propose_item_category({}, D('100')).category is None
    assert proposal('50', '50', complete=True).category is None


@pytest.mark.parametrize('value', [D('NaN'), D('Infinity')])
def test_nonfinite_rejected(value):
    with pytest.raises(ValueError):
        propose_item_category({'groceries': value}, D('100'))


def test_float_rejected_and_unknown_is_not_category():
    with pytest.raises(TypeError):
        propose_item_category({'groceries': 45.0}, D('100'))
    with pytest.raises(ValueError):
        propose_item_category({'unknown': D('40')}, D('100'))


def test_other_remains_a_real_category_and_inputs_unchanged():
    totals = {'other': D('70'), 'groceries': D('30')}
    before = totals.copy()
    assert propose_item_category(totals, D('100'), all_items_reliable=True).category == 'other'
    assert totals == before
