"""Authenticated expense MVP route; existing product endpoint stays compatible."""
from typing import Annotated, Literal
import json

import anyio
from fastapi import APIRouter, Depends
from api_auth import require_account_currency
from fastapi.responses import JSONResponse
from pydantic import Field, JsonValue, StrictStr, StrictInt

from api_evidence_context import get_expense_calculations
from api_product_assistant import BoundedRoute, AssistantRequest
from assistant_foundation.product_tools import StrictModel
from assistant_foundation.expense_calculations import ExpenseCalculations
from assistant_foundation.expense_assistant import ExpenseAssistant
from assistant_foundation.expense_tools import ToolName
from assistant_foundation.intent_provider import OpenAIIntentProvider, ProviderFailure

router = APIRouter(route_class=BoundedRoute)


class ExpenseAssistantResponse(StrictModel):
    schema_version: Literal['expense-assistant-v1']
    request_id: Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{32}$')]
    ok: bool
    status: Literal['ANSWERED','UNSUPPORTED','CLARIFICATION_REQUIRED','INVALID_INPUT','INVALID_MODEL_OUTPUT','PROVIDER_UNAVAILABLE','TOOL_ERROR']
    answer: Annotated[StrictStr,Field(max_length=8192)] | None
    tool: ToolName | None
    tool_calls: Annotated[StrictInt,Field(ge=0,le=1)]
    data: dict[str,JsonValue] | None
    warnings: Annotated[list[StrictStr],Field(max_length=16)]
    reference_date: StrictStr


def create_provider():
    return OpenAIIntentProvider()


def _provider_failure(calculations):
    # Produce the same safe response schema without a real provider invocation.
    class Failed:
        def interpret(self,*args):raise ProviderFailure('UNAVAILABLE')
    return ExpenseAssistant(calculations,Failed()).ask('unavailable')


@router.post('/assistant/expenses',response_model=ExpenseAssistantResponse,
             responses={401:{'description':'Existing Bearer auth required'},413:{'description':'Body too large'},
                        422:{'description':'Invalid message/extra fields'},502:{'description':'Invalid provider output'},503:{'description':'Assistant/tool unavailable'}})
async def expense_assistant(body:AssistantRequest,user_id:Annotated[int,Depends(require_account_currency)],calculations:Annotated[ExpenseCalculations,Depends(get_expense_calculations)]):
    from api_admission import admit_assistant
    lease=admit_assistant(user_id)
    class LazyProvider:
        instance = None
        def interpret(self,*args):
            if self.instance is None:
                self.instance=create_provider()
            return self.instance.interpret(*args)
    try:
        with anyio.fail_after(50):
            result=await anyio.to_thread.run_sync(lambda:lease.run(lambda:ExpenseAssistant(calculations,LazyProvider()).ask(body.message)),abandon_on_cancel=True)
    except (ProviderFailure,TimeoutError):
        result=_provider_failure(calculations)
    finally:
        lease.cancel_pending()
    output=ExpenseAssistantResponse.model_validate_json(json.dumps(result,ensure_ascii=False,allow_nan=False)).model_dump(mode='json')
    if len(json.dumps(output,ensure_ascii=False,allow_nan=False).encode())>98304:
        output.update(ok=False,status='TOOL_ERROR',answer='Слишком много данных. Сузьте запрос.',data=None,warnings=['NARROW_REQUEST_REQUIRED'])
    status=503 if output['status'] in ('PROVIDER_UNAVAILABLE','TOOL_ERROR') else 502 if output['status']=='INVALID_MODEL_OUTPUT' else 422 if output['status']=='INVALID_INPUT' else 200
    return JSONResponse(output,status_code=status)
