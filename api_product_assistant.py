"""Authenticated bounded Product Assistant route. No DB/provider secrets in HTTP DTOs."""
import json,uuid
from typing import Annotated,Literal
import anyio
from fastapi import APIRouter,Depends,Request,Security
from fastapi.routing import APIRoute
from fastapi.security import HTTPBearer,HTTPAuthorizationCredentials
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import StrictStr,Field,field_validator
from api_product_query_context import get_product_query_service
from assistant_foundation.product_query_service import ProductQueryService
from assistant_foundation.product_tools import StrictModel,SummaryOutput,HistoryOutput,ClaimsPolicy,ToolOutput
from assistant_foundation.product_assistant import ProductAssistant
from assistant_foundation.intent_provider import OpenAIIntentProvider,ProviderFailure
from api_auth import get_current_user_id

MESSAGE_BYTES=4096
BODY_BYTES=32768
RESPONSE_BYTES=73728
REQUEST_DEADLINE_SECONDS=50

class AssistantRequest(StrictModel):
    message:Annotated[StrictStr,Field(min_length=1,max_length=4096)]
    @field_validator('message')
    @classmethod
    def bounded(cls,value):
        if not value.strip() or len(value.encode('utf-8'))>MESSAGE_BYTES:raise ValueError('invalid_message')
        return value

Statuses=Literal['ANSWERED','RESOLUTION_UNKNOWN','RESOLUTION_AMBIGUOUS','UNSUPPORTED_INTENT','CLARIFICATION_REQUIRED','UNKNOWN_LANGUAGE','UNBOUND_PRODUCT_PHRASE','INVALID_DATE_OR_PAGINATION','INVALID_INPUT','UNTRUSTED_CONTROL_TEXT','RELATIVE_DATE_UNSUPPORTED','DATE_EXPRESSION_UNSUPPORTED','PROVIDER_UNAVAILABLE','INVALID_MODEL_OUTPUT','VOCABULARY_UNAVAILABLE','TOOL_ERROR','INTERNAL_ERROR']
Intents=Literal['PRODUCT_SPEND','PRODUCT_OCCURRENCE_COUNT','PRODUCT_LATEST','PRODUCT_HISTORY','PRODUCT_PHYSICAL_QUANTITY']
class AssistantResponse(StrictModel):
    schema_version:Literal['assistant-api-v1']='assistant-api-v1'
    request_id:Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{32}$')]
    ok:bool
    status:Statuses
    answer:Annotated[StrictStr,Field(max_length=8192)]|None=None
    intent:Intents|None=None
    resolution_status:Literal['RESOLVED','UNKNOWN','AMBIGUOUS','NOT_RUN']='NOT_RUN'
    data:SummaryOutput|HistoryOutput|None=None
    claims:ClaimsPolicy|None=None
    warnings:Annotated[list[StrictStr],Field(max_length=32)]=Field(default_factory=list)
    error:Literal['PROVIDER_UNAVAILABLE','INVALID_MODEL_OUTPUT','VOCABULARY_UNAVAILABLE','TOOL_UNAVAILABLE','INTERNAL_ERROR']|None=None

class BoundedRoute(APIRoute):
    def get_route_handler(self):
        original=super().get_route_handler()
        async def bounded(request:Request):
            # Bound streamed/chunked bodies too; Content-Length alone is not trusted.
            chunks=[];length=0
            async for chunk in request.stream():
                length+=len(chunk)
                if length>BODY_BYTES:return JSONResponse({'detail':'Request body too large'},status_code=413)
                chunks.append(chunk)
            request._body=b''.join(chunks) # Starlette cached body for FastAPI JSON parsing.
            try:return await original(request)
            except RequestValidationError:
                # Avoid echoing raw prompt, extra fields or arbitrary JSON into errors.
                return JSONResponse({'detail':'Invalid assistant request'},status_code=422)
        return bounded

router=APIRouter(route_class=BoundedRoute)
_bearer_docs=HTTPBearer(auto_error=False,scheme_name='ProductAssistantBearer',description='Existing opaque Bearer session; validated by api_auth.get_current_user_id')
async def _document_bearer(credentials:Annotated[HTTPAuthorizationCredentials|None,Security(_bearer_docs)]):
    # Documentation only; this result NEVER authorizes or chooses a user.
    return None

def create_provider():return OpenAIIntentProvider()

def _error(status,code,http=500,request_id=None):
    return JSONResponse(AssistantResponse(request_id=request_id or uuid.uuid4().hex,ok=False,status=status,error=code).model_dump(mode='json'),status_code=http)

def project(result):
    status=result['status'];request_id=result['request_id']
    if status in ('PROVIDER_UNAVAILABLE','VOCABULARY_UNAVAILABLE'):
        return _error(status,status,503,request_id)
    if status=='INVALID_MODEL_OUTPUT':return _error(status,status,502,request_id)
    if status=='TOOL_ERROR':return _error(status,'TOOL_UNAVAILABLE',503,request_id)
    values=dict(request_id=request_id,ok=True,status=status)
    if status=='ANSWERED':
        # Validate the JSON wire representation (strict tuple fields serialize as arrays).
        tool=ToolOutput.model_validate_json(json.dumps(result['tool_result'],allow_nan=False))
        if not tool.ok or tool.result is None or tool.claim_policy is None:raise ValueError('invalid_tool')
        values.update(answer=result['answer'],intent=result['intent_type'],resolution_status='RESOLVED',data=tool.result,claims=tool.claim_policy,warnings=tool.result.warnings)
    elif status=='RESOLUTION_UNKNOWN':values['resolution_status']='UNKNOWN'
    elif status=='RESOLUTION_AMBIGUOUS':values['resolution_status']='AMBIGUOUS'
    output=AssistantResponse(**values).model_dump(mode='json')
    encoded=json.dumps(output,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    if len(encoded)>RESPONSE_BYTES:return _error('INTERNAL_ERROR','INTERNAL_ERROR')
    return JSONResponse(output)

@router.post('/assistant/product',response_model=AssistantResponse,
             dependencies=[Depends(_document_bearer)],
             responses={401:{'description':'Missing/invalid existing Bearer session'},422:{'description':'Invalid or extra request fields'},413:{'description':'Raw body exceeds limit'},502:{'model':AssistantResponse},503:{'model':AssistantResponse},500:{'model':AssistantResponse}})
async def product_assistant(body:AssistantRequest,service:Annotated[ProductQueryService,Depends(get_product_query_service)],user_id:Annotated[int,Depends(get_current_user_id)]):
    from api_admission import admit_assistant
    lease=admit_assistant(user_id)
    try:
        with anyio.fail_after(REQUEST_DEADLINE_SECONDS):
            result=await anyio.to_thread.run_sync(lambda:lease.run(lambda:ProductAssistant(service,create_provider()).ask(body.message)),abandon_on_cancel=True)
        return project(result)
    except (ProviderFailure,TimeoutError):return _error('PROVIDER_UNAVAILABLE','PROVIDER_UNAVAILABLE',503)
    except Exception:return _error('INTERNAL_ERROR','INTERNAL_ERROR')
    finally:lease.cancel_pending()
