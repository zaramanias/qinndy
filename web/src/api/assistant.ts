import { apiFetch, ApiError, readJson } from './client'

export const assistantStatuses = ['ANSWERED', 'UNSUPPORTED', 'CLARIFICATION_REQUIRED', 'INVALID_INPUT', 'INVALID_MODEL_OUTPUT', 'PROVIDER_UNAVAILABLE', 'TOOL_ERROR'] as const
export const assistantTools = ['spend_summary', 'top_expenses', 'spend_by_group', 'compare_periods', 'list_expenses', 'receipt_items'] as const
type AssistantStatus = typeof assistantStatuses[number]
type AssistantTool = typeof assistantTools[number]
type JsonValue = null | boolean | number | string | JsonValue[] | { [key: string]: JsonValue }
export interface AssistantResponse {
  schema_version: 'expense-assistant-v1'
  request_id: string
  ok: boolean
  status: AssistantStatus
  answer: string | null
  tool: AssistantTool | null
  tool_calls: number
  data: { [key: string]: JsonValue } | null
  warnings: string[]
  reference_date: string
}
export class AssistantError extends Error {}
const malformed = () => new AssistantError('Сервер вернул некорректный ответ ассистента. Попробуйте ещё раз.')
const record = (v: unknown): v is Record<string, unknown> => v !== null && typeof v === 'object' && !Array.isArray(v)
const jsonValue = (v: unknown): v is JsonValue => v === null || typeof v === 'string' || typeof v === 'boolean' ||
  (typeof v === 'number' && Number.isFinite(v)) || (Array.isArray(v) ? v.every(jsonValue) : record(v) && Object.values(v).every(jsonValue))
const jsonObject = (v: unknown): v is { [key: string]: JsonValue } => record(v) && Object.values(v).every(jsonValue)
const statusValue = (v: unknown): v is AssistantStatus => assistantStatuses.some(status => status === v)
const toolValue = (v: unknown): v is AssistantTool => assistantTools.some(tool => tool === v)
const strings = (v: unknown): v is string[] => Array.isArray(v) && v.every(item => typeof item === 'string')
export function parseAssistantResponse(value: unknown): AssistantResponse {
  const keys = ['schema_version', 'request_id', 'ok', 'status', 'answer', 'tool', 'tool_calls', 'data', 'warnings', 'reference_date']
  if (!record(value) || Object.keys(value).length !== keys.length || !keys.every(key => Object.hasOwn(value, key)) ||
      value.schema_version !== 'expense-assistant-v1' || typeof value.request_id !== 'string' || !/^[a-f0-9]{32}$/.test(value.request_id) ||
      typeof value.ok !== 'boolean' || !statusValue(value.status) ||
      !(value.answer === null || (typeof value.answer === 'string' && [...value.answer].length <= 8192)) ||
      !(value.tool === null || toolValue(value.tool)) || typeof value.tool_calls !== 'number' || !Number.isInteger(value.tool_calls) || value.tool_calls < 0 || value.tool_calls > 1 ||
      !(value.data === null || jsonObject(value.data)) || !strings(value.warnings) || value.warnings.length > 16 || typeof value.reference_date !== 'string') throw malformed()
  return { schema_version: value.schema_version, request_id: value.request_id, ok: value.ok, status: value.status,
    answer: value.answer, tool: value.tool, tool_calls: value.tool_calls, data: value.data, warnings: value.warnings, reference_date: value.reference_date }
}
export function validateAssistantMessage(message: string): string {
  if (!message.trim()) throw new AssistantError('Введите вопрос о расходах.')
  if ([...message].length > 4096 || new TextEncoder().encode(message).length > 4096) throw new AssistantError('Вопрос слишком длинный. Сократите его до 4096 байт.')
  return message.trim()
}
export function assistantResponseText(response: AssistantResponse): string {
  switch (response.status) {
    case 'ANSWERED': return response.answer ?? 'Ассистент не вернул текст ответа. Попробуйте уточнить вопрос.'
    case 'CLARIFICATION_REQUIRED': return response.answer || 'Уточните вопрос, пожалуйста.'
    case 'UNSUPPORTED': return response.answer || 'Пока я не могу ответить на этот вопрос о расходах.'
    case 'INVALID_INPUT': return 'Проверьте вопрос и попробуйте ещё раз.'
    case 'PROVIDER_UNAVAILABLE': return 'Ассистент временно недоступен. Попробуйте ещё раз.'
    case 'TOOL_ERROR': return 'Не удалось получить данные о расходах. Попробуйте ещё раз.'
    case 'INVALID_MODEL_OUTPUT': return 'Не удалось обработать ответ. Попробуйте ещё раз.'
  }
}
export interface ConversationTurn { role: 'user' | 'assistant'; content: string }
export function boundedAssistantHistory(turns: ConversationTurn[]): ConversationTurn[] {
  const selected: ConversationTurn[] = []
  let bytes = 0
  for (const turn of [...turns].reverse()) {
    const size = new TextEncoder().encode(turn.content).length
    if (!turn.content.trim() || [...turn.content].length > 4096 || size > 4096) break
    if (selected.length === 8 || bytes + size > 16384) break
    selected.push({ role: turn.role, content: turn.content }); bytes += size
  }
  return selected.reverse()
}
export async function askExpenseAssistant(input: string, history: ConversationTurn[] = []): Promise<AssistantResponse> {
  const message = validateAssistantMessage(input)
  let response: Response
  try {
    response = await apiFetch('/assistant/expenses', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, ...(history.length ? { history: boundedAssistantHistory(history) } : {}) }), signal: AbortSignal.timeout(55000) }, true, [502, 503])
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.status === 401) throw error
      if (error.status === 403) throw new AssistantError('Выберите основную валюту в настройках аккаунта.')
      if (error.status === 413 || error.status === 422) throw new AssistantError('Проверьте длину и текст вопроса. Попробуйте ещё раз.')
      if (error.status === 429) throw new AssistantError('Слишком много запросов. Попробуйте позже.')
    }
    throw new AssistantError('Не удалось отправить вопрос. Проверьте соединение и попробуйте ещё раз.')
  }
  try { return parseAssistantResponse(await readJson(response)) }
  catch { throw malformed() }
}
