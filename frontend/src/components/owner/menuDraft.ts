// 메뉴 편집 행의 상태와 검증. 화면 컴포넌트와 분리해 둔다.
import type { Menu, MenuUpdate } from '../../types'

export interface Draft {
  name: string
  price: string
  stock: string
}

export interface RowState {
  /** 서버에 저장된 값 */
  menu: Menu
  /** 화면에서 고치는 값 */
  draft: Draft
  saving: boolean
  result?: { ok: boolean; text: string }
}

export const toDraft = (m: Menu): Draft => ({ name: m.name, price: String(m.price), stock: String(m.stock) })

export function newRow(m: Menu): RowState {
  return { menu: m, draft: toDraft(m), saving: false }
}

/** 칸별로 사용자가 고친 적이 있는지(서버 값과 다른지) */
function edited(row: RowState): Record<keyof Draft, boolean> {
  const base = toDraft(row.menu)
  return { name: row.draft.name !== base.name, price: row.draft.price !== base.price, stock: row.draft.stock !== base.stock }
}

/**
 * 서버에서 새 메뉴 값이 오면 반영한다. 사용자가 고치고 있는 칸은 덮어쓰지 않고,
 * force에 든 칸은 서버 값으로 맞춘다(방금 저장한 칸).
 */
export function mergeServer(row: RowState, next: Menu, force: (keyof Draft)[] = []): RowState {
  const e = edited(row)
  const fresh = toDraft(next)
  const pick = (k: keyof Draft) => (e[k] && !force.includes(k) ? row.draft[k] : fresh[k])
  return { ...row, menu: next, draft: { name: pick('name'), price: pick('price'), stock: pick('stock') } }
}

export function isDirty(row: RowState): boolean {
  const e = edited(row)
  return e.name || e.price || e.stock
}

export const INT = /^\d+$/

/** 검증하고, 통과하면 저장할 본문을 돌려준다. */
export function validate(d: Draft): { body?: MenuUpdate; errors: Partial<Record<keyof Draft, string>> } {
  const errors: Partial<Record<keyof Draft, string>> = {}
  const name = d.name.trim()
  if (!name) errors.name = '이름을 입력해 주세요.'
  const price = Number(d.price)
  if (!INT.test(d.price.trim()) || !Number.isSafeInteger(price)) errors.price = '가격은 0 이상의 정수(원)로 입력해 주세요.'
  const stock = Number(d.stock)
  if (!INT.test(d.stock.trim()) || !Number.isSafeInteger(stock)) errors.stock = '재고는 0 이상의 정수로 입력해 주세요.'
  if (Object.keys(errors).length) return { errors }
  return { body: { name, price, stock }, errors }
}
