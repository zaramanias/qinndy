"""Internal trusted occurrence persistence; transaction belongs to receipt writer."""
import json
from decimal import Decimal
from assistant_foundation.literal_identity import resolve,encode,digest

def persist(conn,user_id,item_id,occurrence,authority):
 if conn.execute("PRAGMA foreign_keys").fetchone()[0]!=1:raise ValueError("foreign_keys_required")
 row=conn.execute('''SELECT i.original_name,s.source_hash,q.parsed_json FROM assistant_receipt_items i
 JOIN expenses e ON e.id=i.expense_id JOIN assistant_receipt_sources s ON s.expense_id=e.id
 JOIN assistant_item_quantities q ON q.item_id=i.id WHERE i.id=? AND e.user_id=?''',(item_id,user_id)).fetchone()
 if row is None:raise ValueError('unavailable_occurrence')
 if row[0]!=occurrence['literal_name'] or row[1]!=occurrence['source_hash']:raise ValueError('occurrence_source_conflict')
 parsed=json.loads(row[2])
 if parsed['verification']['name']!=occurrence['name_verification']:raise ValueError('verification_conflict')
 result=resolve(occurrence,authority)
 if result['status']!='MATCH':return False
 a=result['authority'];ns,registry,version,concept=result['identity'].split(':')
 values={'item_id':item_id,'identity_kind':'concept','namespace':ns+':'+registry,'registry_version':version,'concept_id':concept,'identity_ref':result['identity'],'alias_id':result['alias_id'],'normalization_source':'alias_match','status':'confirmed','authority_manifest_hash':a['manifest_hash'],'registry_hash':a['registry_hash'],'review_hash':a['review_hash'],'decision_id':a['decision_id'],'source_hash':occurrence['source_hash'],'evidence_json':encode(result['occurrence_evidence']).decode(),'verification_hash':digest(encode(parsed))}
 previous=conn.execute('SELECT '+','.join(values)+' FROM occurrence_concept_identity WHERE item_id=?',(item_id,)).fetchone()
 if previous:
  if tuple(values.values())!=tuple(previous):raise ValueError('identity_conflict')
  return False
 conn.execute('INSERT INTO occurrence_concept_identity('+','.join(values)+') VALUES('+','.join('?' for _ in values)+')',tuple(values.values()))
 return True
