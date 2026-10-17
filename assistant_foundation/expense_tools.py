"""Five fixed internal MVP tools. No dynamic registry, SQL or provider access."""
from dataclasses import asdict
import json
from typing import Annotated, Literal

from pydantic import Field, StrictInt, StrictStr, model_validator, field_validator
from .product_tools import StrictModel
from .evidence_reader import EvidenceReader, EvidenceReadError, _date_range
from .expense_calculations import ExpenseCalculations, CalculationError
from .currency_policy import expense_denomination as denomination

INPUT_BYTES = 8192
OUTPUT_BYTES = 65536
ToolName = Literal['spend_summary','top_expenses','spend_by_group','compare_periods','list_expenses','receipt_items']
Date = Annotated[StrictStr, Field(pattern=r'^\d{4}-\d{2}-\d{2}$')]
Filter = Annotated[StrictStr, Field(min_length=1,max_length=128)]
Limit = Annotated[StrictInt, Field(ge=1,le=20)]
Offset = Annotated[StrictInt, Field(ge=0,le=1000)]


class PeriodInput(StrictModel):
    date_from: Date
    date_to: Date

    @model_validator(mode='after')
    def bounded_dates(self):
        _date_range(self.date_from,self.date_to)
        return self


class SummaryInput(PeriodInput):
    merchant: Filter | None = None
    category: Filter | None = None

    @field_validator('merchant','category')
    @classmethod
    def bounded_filters(cls,value):
        if value is not None and (not value.strip() or len(value.encode())>128):raise ValueError('invalid_filter')
        return value


class TopInput(SummaryInput):
    limit: Limit = 5
    offset: Offset = 0


class GroupInput(TopInput):
    group_by: Literal['merchant','category']
    order: Literal['label','largest'] = 'label'


class CompareInput(StrictModel):
    first_from: Date
    first_to: Date
    second_from: Date
    second_to: Date
    merchant: Filter | None = None
    category: Filter | None = None

    @field_validator('merchant','category')
    @classmethod
    def bounded_filters(cls,value):
        return SummaryInput.bounded_filters(value)

    @model_validator(mode='after')
    def bounded_dates(self):
        _date_range(self.first_from,self.first_to)
        _date_range(self.second_from,self.second_to)
        return self


class ListInput(PeriodInput):
    limit: Limit = 10
    offset: Offset = 0


# Static schemas; no name-to-method reflection or arbitrary field dispatch.
SCHEMAS = {name: model.model_json_schema() for name,model in (
    ('spend_summary',SummaryInput),('top_expenses',TopInput),
    ('spend_by_group',GroupInput),('compare_periods',CompareInput),('list_expenses',ListInput))}


def _decode(args):
    if type(args) is str:
        if len(args.encode()) > INPUT_BYTES:
            raise ValueError()
        def unique(pairs):
            result = {}
            for k,v in pairs:
                if k in result:raise ValueError()
                result[k]=v
            return result
        args = json.loads(args,object_pairs_hook=unique,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    if type(args) is not dict or len(json.dumps(args,allow_nan=False).encode()) > INPUT_BYTES:
        raise ValueError()
    return args


class ExpenseToolDispatcher:
    def __init__(self, calculations):
        if not isinstance(calculations,ExpenseCalculations):
            raise ValueError('authenticated_calculations_required')
        self.calculations = calculations

    def execute(self, tool, arguments):
        error = lambda code: {'ok':False,'tool':tool if type(tool) is str and tool in SCHEMAS else None,'result':None,'warnings':[],'error':code}
        if type(tool) is not str or tool not in SCHEMAS:
            return error('UNSUPPORTED_TOOL')
        try:
            args = _decode(arguments)
            if tool == 'spend_summary':
                data = self.calculations.summarize_spending(**SummaryInput.model_validate(args).model_dump())
            elif tool == 'top_expenses':
                data = self.calculations.top_expenses(**TopInput.model_validate(args).model_dump())
            elif tool == 'spend_by_group':
                values = GroupInput.model_validate(args).model_dump()
                order = values.pop('order')
                if order == 'largest':
                    if values.pop('offset') != 0:raise ValueError()
                    data = self.calculations.largest_spending_groups(**values)
                else:
                    data = self.calculations.group_spending(**values)
            elif tool == 'compare_periods':
                data = self.calculations.compare_periods(**CompareInput.model_validate(args).model_dump())
            else:
                values = ListInput.model_validate(args).model_dump()
                page = self.calculations._reader.list_expenses(**values)
                data = None
            result = asdict(data) if data is not None else {
                'period':{'date_from':values['date_from'],'date_to_exclusive':values['date_to']},
                'page':asdict(page),
                'coverage':{'returned_records':len(page.rows),'complete_history':False,'item_completeness':'NOT_ASSESSED'},
            }
            if tool == 'list_expenses':
                result['denominations'] = [dict(expense_id=row.expense_id, currency=denomination(row.currency)[0],
                    currency_state=denomination(row.currency)[1],currency_source=denomination(row.currency)[2]) for row in page.rows]
            if tool == 'compare_periods':
                warnings = sorted(set(result['first']['coverage']['limitations']+result['second']['coverage']['limitations']))
                if not result['changes'] and (result['first']['coverage']['expense_count'] or result['second']['coverage']['expense_count']):
                    warnings.append('CURRENCY_PERIODS_NOT_COMPARABLE')
                if len(result['changes'])>1 and 'NO_COMBINED_TOTAL_OR_CROSS_CURRENCY_RANK' not in warnings:
                    warnings.append('NO_COMBINED_TOTAL_OR_CROSS_CURRENCY_RANK')
            elif tool == 'list_expenses':
                warnings = ['RECORDED_EXPENSES_ONLY','ITEM_COMPLETENESS_NOT_CLAIMED']
                if any(denomination(row.currency)[1] == 'UNKNOWN' for row in page.rows):warnings.append('UNKNOWN_CURRENCY_NOMINAL_ONLY')
                if len({denomination(row.currency)[0] for row in page.rows})>1:
                    warnings.append('NO_COMBINED_TOTAL_OR_CROSS_CURRENCY_RANK')
                if page.has_more:warnings.append('PAGE_ONLY')
            else:
                summary = result.get('summary',result)
                warnings = list(summary['coverage']['limitations'])
                if tool == 'top_expenses' and any(x['has_more'] for x in result['rankings']):warnings.append('PAGE_ONLY')
                if tool == 'spend_by_group' and result.get('has_more'):warnings.append('PAGE_ONLY')
            output = {'ok':True,'tool':tool,'result':result,'warnings':warnings,'error':None}
            if len(json.dumps(output,ensure_ascii=False,allow_nan=False).encode()) > OUTPUT_BYTES:
                return error('OUTPUT_LIMIT_EXCEEDED')
            return output
        except (CalculationError,EvidenceReadError) as exc:
            if str(exc) in ('calculation_record_limit_exceeded','output_limit_exceeded','evidence_too_large_or_invalid'):
                return error('NARROW_REQUEST_REQUIRED')
            return error('TOOL_UNAVAILABLE')
        except (ValueError,TypeError):
            return error('INVALID_ARGUMENTS')
        except Exception:
            return error('TOOL_UNAVAILABLE')
