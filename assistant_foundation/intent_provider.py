"""Responses transport adapted from Stage9A provider, without dataset/tool imports."""
import json,os,time
from typing import Protocol
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError

class ProviderFailure(Exception):pass
class IntentProvider(Protocol):
    def interpret(self,text:str,schema:dict,instructions:str)->dict:...

def decode_response(value):
    if not isinstance(value,dict) or value.get('status')!='completed':raise ProviderFailure('INCOMPLETE')
    parts=[]
    for item in value.get('output',[]):
        if item.get('type')=='reasoning':continue
        if item.get('type')!='message' or item.get('role')!='assistant':raise ProviderFailure('INVALID_RESPONSE')
        for content in item.get('content',[]):
            if content.get('type')!='output_text':raise ProviderFailure('REFUSED_OR_INVALID')
            parts.append(content.get('text'))
    if len(parts)!=1 or not isinstance(parts[0],str) or len(parts[0].encode())>8192:raise ProviderFailure('INVALID_RESPONSE')
    def pairs(xs):
        d={}
        for k,v in xs:
            if k in d:raise ValueError()
            d[k]=v
        return d
    try:return json.loads(parts[0],object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
    except (ValueError,TypeError):raise ProviderFailure('INVALID_JSON') from None

class OpenAIIntentProvider:
    def __init__(self):
        self._deadline=None
        self._key=os.environ.get('OPENAI_API_KEY')
        self.model=os.environ.get('QINNDY_ASSISTANT_MODEL','gpt-5.4-mini')
        if not self._key:raise ProviderFailure('CONFIGURATION')
    def interpret(self,text,schema,instructions):
        # Two bounded beta interpretations share the existing 45-second budget.
        now=time.monotonic()
        if self._deadline is None:self._deadline=now+45
        remaining=self._deadline-now
        if remaining<=0:raise ProviderFailure('DEADLINE')
        body=dict(model=self.model,store=False,instructions=instructions,input=[{'role':'user','content':text}],max_output_tokens=1200,text={'format':{'type':'json_schema','name':'product_intent','strict':True,'schema':schema}})
        request=Request('https://api.openai.com/v1/responses',data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+self._key,'Content-Type':'application/json'},method='POST')
        try:
            with urlopen(request,timeout=remaining) as r:b=r.read(131073)
            if len(b)>131072:raise ProviderFailure('RESPONSE_TOO_LARGE')
            return decode_response(json.loads(b))
        except HTTPError:raise ProviderFailure('HTTP') from None
        except (TimeoutError,URLError,OSError):raise ProviderFailure('TRANSPORT') from None
        except (ValueError,TypeError,AttributeError):raise ProviderFailure('INVALID_RESPONSE') from None
