"""Evaluator contract tests; synthetic labels do not alter parser expectations."""
from copy import deepcopy
from pathlib import Path

from receipt_content_evaluate import evaluate, run


def sample():
    v=lambda x: {'status':'verified','value':x}
    gold={'id':'test','coverage':'complete','metadata':{},'items':[
        {'status':'verified','name':'POLLO','amount':'2.00','source_lines':[0],
         'product_type':v('food'),'category_id':v('groceries')}],
        'expected':{'category':v('groceries'),'needs_context':v(None),'category_totals':v({'groceries':'2.00'})}}
    row={'item':{'name':'POLLO','amount':'2.00','source_lines':[0]},'classification':{'product_type':'food','category_id':'groceries'}}
    actual={'receipt':{},'content_analysis':{'items':[row],'proposal':{'category':'groceries'},'needs_context':None,'category_totals':{'groceries':'2.00'},'unknown_total':'0','explanation':'test'}}
    return gold,actual


def test_correct_and_independent_classifier():
    g,a=sample();r=evaluate(g,a,['POLLO 2.00'])
    assert r['counts']['found']==1
    assert r['items'][0]['classifier_on_gold_name']['product_type']['status']=='correct'
    assert r['allocation']['status']=='correct'


def test_wrong_amount_still_matches_identity():
    g,a=sample();a['content_analysis']['items'][0]['item']['amount']='3.00'
    r=evaluate(g,a,['POLLO 2.00']);assert r['counts']['found']==1
    assert r['counts']['amount_errors']==1


def test_missing_extraction_and_missing_ocr_separate():
    g,a=sample();a['content_analysis']['items']=[]
    assert evaluate(g,a,['POLLO'])['counts']['missing']==1
    g['items'][0]['source_lines']=[]
    r=evaluate(g,a,[]);assert r['counts']['ocr_missing']==1 and r['counts']['missing']==0


def test_unverified_not_correct_or_false_positive():
    g,a=sample();g['items'][0]['status']='unverified'
    r=evaluate(g,a,['POLLO']);assert r['counts']['found']==0
    assert r['counts']['spurious']==0 and r['counts']['unscored_predictions']==1


def test_partial_coverage_not_false_positive():
    g,a=sample();g['items']=[];g['coverage']='partial'
    assert evaluate(g,a,['POLLO'])['counts']['spurious']==0
    g['coverage']='complete'
    assert evaluate(g,a,['POLLO'])['counts']['spurious']==1


def test_duplicate_candidates_not_both_correct():
    g,a=sample();a['content_analysis']['items']*=2
    r=evaluate(g,a,['POLLO']);assert r['counts']['found']==0
    assert r['counts']['alignment_ambiguous']==1


def test_anchor_reports_packaging_as_extra():
    g,a=sample();g['items'][0].update(source_lines=[0,1],match_lines=[0])
    extra=deepcopy(a['content_analysis']['items'][0]);extra['item']['source_lines']=[1]
    a['content_analysis']['items'].append(extra)
    r=evaluate(g,a,['POLLO','packaging']);assert r['counts']['found']==1 and r['counts']['spurious']==1


def test_false_confidence_and_unverified_decision():
    g,a=sample();g['expected']['category']['value']=None
    assert evaluate(g,a,['POLLO'])['false_confident_decision']
    g['expected']['category']['status']='unverified'
    r=evaluate(g,a,['POLLO']);assert not r['confidence_evaluable'] and not r['false_confident_decision']


def test_context_and_allocation_errors():
    g,a=sample();a['content_analysis']['needs_context']={'product_type':'stationery','options':['school']}
    a['content_analysis']['category_totals']={}
    r=evaluate(g,a,['POLLO']);assert r['needs_context']['status']=='error'
    assert r['allocation']['deltas']['groceries']==-2




def test_classifier_stage_not_hidden_by_correct_extraction():
    g,a=sample();a['content_analysis']['items'][0]['classification']['category_id']='school'
    r=evaluate(g,a,['POLLO'])['items'][0]
    assert r['classifier_on_extracted_name']['category_id']['status']=='error'
    assert r['classifier_on_gold_name']['category_id']['status']=='correct'


def test_evaluation_does_not_mutate_inputs():
    g,a=sample();before=deepcopy((g,a));evaluate(g,a,['POLLO'])
    assert (g,a)==before




def test_financial_controls_do_not_double_count_discount_or_payment():
    from receipt_content_evaluate import financial_check
    g,a=sample()
    v=lambda x: {'status':'verified','value':x}
    g['financial_controls']={'products_total':v('108.88'),'adjustments_total':v('-1.37'),'payable_total':v('107.51')}
    g['discounts']=[{'amount':v('-1.37')}]
    g['non_item_lines']=[{'role':'payment','amount':v('110.00')},{'role':'change','amount':v('2.49')}]
    a['receipt']['total']='107.51'
    r=financial_check(g,a)
    assert r['controls_reconcile']
    assert r['parser_payable']['status']=='correct'
    assert r['annotated_products_total']==2
    g['financial_controls']['payable_total']=v('106.14')
    assert not financial_check(g,a)['controls_reconcile']
