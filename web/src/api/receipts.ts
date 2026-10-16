import { apiFetch, readJson } from './client'
export interface ReceiptFields { merchant: string; category: string; total: number; date: string | null }
export interface PreparedReceipt { pending_receipt_id: string; analysis: { receipt: ReceiptFields } }
export function uploadError(file: File): string {
  if (!/\.(jpe?g|png|webp)$/i.test(file.name)) return 'Поддерживаются JPG, PNG и WEBP. HEIC и PDF пока не поддерживаются.'
  if (file.size > 20 * 1024 * 1024) return 'Файл слишком большой. Максимум 20 MB.'
  if (!file.size) return 'Выбран пустой файл.'
  return ''
}
export async function prepareReceipt(file: File): Promise<PreparedReceipt> {
  const form = new FormData()
  const type = /\.png$/i.test(file.name) ? 'image/png' : /\.webp$/i.test(file.name) ? 'image/webp' : 'image/jpeg'
  form.append('file', file.type.startsWith('image/') ? file : new File([file], file.name, { type }))
  const data = await readJson(await apiFetch('/receipts/prepare', { method: 'POST', body: form }, true))
  const receipt = (data.analysis as PreparedReceipt['analysis'] | undefined)?.receipt
  if (typeof data.pending_receipt_id !== 'string' || !data.pending_receipt_id || !receipt || typeof receipt.merchant !== 'string' || typeof receipt.category !== 'string' || !Number.isFinite(receipt.total) || !(receipt.date === null || typeof receipt.date === 'string')) throw new Error('Сервер вернул некорректный результат распознавания.')
  return data as unknown as PreparedReceipt
}
export async function confirmReceipt(id: string, fields: ReceiptFields) {
  const { merchant, category, total, date } = fields
  const data = await readJson(await apiFetch(`/receipts/pending/${encodeURIComponent(id)}/confirm`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ merchant, category, total, date }) }, true))
  if (data.status !== 'ok' || typeof data.duplicate_purchase !== 'boolean') throw new Error('Сервер вернул некорректный ответ.')
  return { duplicate_purchase: data.duplicate_purchase }
}
export async function cancelReceipt(id: string) {
  const data = await readJson(await apiFetch(`/receipts/pending/${encodeURIComponent(id)}`, { method: 'DELETE' }, true))
  if (data.status !== 'ok') throw new Error('Сервер вернул некорректный ответ.')
}

export async function getPendingReceipts(): Promise<PreparedReceipt[]> {
  const response = await apiFetch('/receipts/pending', undefined, true)
  try {
    const data: unknown = await response.json()
    if (!Array.isArray(data) || !data.every(row => {
      const receipt = row?.analysis?.receipt
      return typeof row?.pending_receipt_id === 'string' && row.pending_receipt_id && receipt &&
        typeof receipt.merchant === 'string' && typeof receipt.category === 'string' &&
        typeof receipt.total === 'number' && Number.isFinite(receipt.total) &&
        (receipt.date === null || typeof receipt.date === 'string')
    })) throw new Error()
    return data
  } catch { throw new Error('Не удалось прочитать незавершённые чеки.') }
}
