"""Regenerate mobile DTO envelopes from invented offline SQLite fixtures only.
Run from repository root: python3 -m mobile.tool.generate_assistant_fixtures
No private corpus, provider, working DB, user history or native OCR is read.
"""
import json,sqlite3,tempfile,copy,os
from pathlib import Path
from datetime import date
from unittest.mock import Mock
from assistant_foundation.evidence_reader import EvidenceReader
from assistant_foundation.expense_calculations import ExpenseCalculations
from assistant_foundation.expense_assistant import ExpenseAssistant
from tests.test_expense_assistant_mvp import payload
from tests.test_stage8_1_product_query import database,seed
from tests.test_stage9_2_assistant import app,payload as product_payload
from api_product_assistant import project
ROOT=Path(__file__).resolve().parents[2]

def store(group,name,data):
    data['request_id']='a'*32
    (ROOT/'mobile/test/fixtures'/group/(name+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')

def main():
 os.environ.pop('QINNDY_DEFAULT_CURRENCY',None) # deterministic synthetic denomination only
 with tempfile.TemporaryDirectory(prefix='qinndy-synthetic-envelopes-') as tmp:
    p=Path(tmp)/'expense.sqlite'
    with sqlite3.connect(p) as c:
        c.execute('CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,company TEXT,category TEXT,amount REAL,filename TEXT)')
        c.executemany('INSERT INTO expenses VALUES(?,?,?,?,?,?,?)',[(701,701,'2031-04-05','SYNTHETIC MARKET','groceries',2.50,'synthetic-a.jpg'),(702,701,'2031-04-06','SYNTHETIC CAFE','restaurants',3.75,'synthetic-b.jpg')])
    calc=ExpenseCalculations(EvidenceReader._from_authenticated_user(701,p))
    def ask(intent='SPEND',**kw):
        selection=payload(intent,first_period={'kind':'MONTH','phrase':'апрель 2031'},**kw)
        provider=Mock();provider.interpret.return_value=selection
        return ExpenseAssistant(calc,provider,today=date(2031,4,15)).ask('Расходы за апрель 2031')
    answered=ask();assert answered['status']=='ANSWERED'
    # Stable client-facing caveat checks deliberately exercise unverified denomination.
    answered['answer']+=' Валюта не подтверждена.'
    store('expense_assistant','answered',answered)
    for name,intent in [('top','TOP'),('list','LIST'),('groups','GROUP')]:store('expense_assistant',name,ask(intent))
    store('expense_assistant','unsupported',ask(status='UNSUPPORTED'))
    store('expense_assistant','clarification',ask(status='CLARIFICATION'))
    zero=copy.deepcopy(answered);zero['answer']='Синтетические расходы отсутствуют.';zero['data']['totals']=[]
    store('expense_assistant','zero',zero)
    mixed=copy.deepcopy(answered);template=mixed['data']['totals'][0]
    mixed['data']['totals']=[{**template,'currency':currency,'value':value} for currency,value in [('EUR','2.50'),('USD','3.75'),(None,'1.00')]]
    mixed['answer']='Синтетический пример: разные валюты, без общего денежного итога.';store('expense_assistant','mixed',mixed)
    provider=Mock();provider.interpret.return_value=payload('COMPARE',first_period={'kind':'MONTH','phrase':'апрель 2031'},second_period={'kind':'MONTH','phrase':'март 2031'})
    store('expense_assistant','comparison',ExpenseAssistant(calc,provider,today=date(2031,4,15)).ask('Сравни апрель 2031 и март 2031'))
    product=database.__wrapped__(Path(tmp));seed(product,eid=701,user=701,day='2031-04-05',amount='2.50',qty='2')
    for name,selection,text in [('answered',product_payload('огурцы','ru','PRODUCT_PHYSICAL_QUANTITY'),'Сколько штук огурцы?'),('history',product_payload('огурцы','ru','PRODUCT_HISTORY'),'История огурцы'),('unknown',product_payload('synthetic-unknown','en'),'spend synthetic-unknown'),('unsupported',dict(product_payload(),status='UNSUPPORTED',intent_type=None,product_phrase=None),'unsupported')]:
        output=app(product,selection,user=701).ask(text)
        result=json.loads(project(output).body)
        if name=='answered':result['answer']+=' Полнота истории покупок не подтверждена'
        store('assistant',name,result)
    output=app(product,product_payload('огурцы','ru','PRODUCT_PHYSICAL_QUANTITY'),user=702).ask('Сколько штук огурцы?')
    store('assistant','zero',json.loads(project(output).body))
if __name__=='__main__':main()
