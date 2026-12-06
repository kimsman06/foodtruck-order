// 사업자 메뉴 화면의 메뉴 한 줄: 이름, 가격, 재고 편집과 행별 저장.
import { Button } from '../ui'
import { won } from '../../lib/format'
import type { MenuUpdate } from '../../types'
import { type Draft, type RowState, INT, isDirty, validate } from './menuDraft'

interface Props {
  row: RowState
  onDraft: (menuId: string, patch: Partial<Draft>) => void
  onSave: (menuId: string, body: MenuUpdate, saved: (keyof Draft)[], okText: string) => void
  onReset: (menuId: string) => void
}

const inputBase =
  'rounded-xl border bg-white px-3 py-2.5 text-lg font-semibold text-stone-900 outline-none focus:ring-2 disabled:bg-stone-50 disabled:text-stone-400'
const inputClass = (bad?: string) =>
  `${inputBase} ${bad ? 'border-rose-400 focus:ring-rose-300' : 'border-stone-200 focus:border-brand-400 focus:ring-brand-200'}`

export function MenuRow({ row, onDraft, onSave, onReset }: Props) {
  const { menu, draft, saving, result } = row
  const id = menu.menuId
  const dirty = isDirty(row)
  const { body, errors } = validate(draft)
  const soldOut = menu.stock === 0
  const stockNum = INT.test(draft.stock.trim()) ? Number(draft.stock) : menu.stock

  const step = (delta: number) => onDraft(id, { stock: String(Math.max(0, stockNum + delta)) })

  return (
    <li className={`rounded-2xl bg-white p-4 shadow-sm ring-1 ${dirty ? 'ring-2 ring-brand-300' : 'ring-stone-200'}`}>
      <div className="flex items-center gap-2">
        <span className="text-xs font-semibold text-stone-400">{id}</span>
        {soldOut ? (
          <span className="rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-bold text-rose-700">품절</span>
        ) : (
          <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-bold text-emerald-700">
            판매 중 · 재고 {menu.stock}
          </span>
        )}
        {dirty && <span className="ml-auto rounded-full bg-brand-100 px-2.5 py-0.5 text-xs font-bold text-brand-700">변경됨</span>}
      </div>

      <div className="mt-3 grid gap-3 sm:grid-cols-[1fr_9rem]">
        <label className="block">
          <span className="mb-1 block text-sm font-semibold text-stone-600">이름</span>
          <input
            className={`${inputClass(errors.name)} w-full`}
            value={draft.name}
            disabled={saving}
            maxLength={40}
            onChange={(e) => onDraft(id, { name: e.target.value })}
          />
        </label>
        <label className="block">
          <span className="mb-1 block text-sm font-semibold text-stone-600">가격(원)</span>
          <input
            className={`${inputClass(errors.price)} w-full text-right tabular-nums`}
            value={draft.price}
            disabled={saving}
            inputMode="numeric"
            onChange={(e) => onDraft(id, { price: e.target.value.replace(/[,\s원]/g, '') })}
          />
        </label>
      </div>

      <div className="mt-3">
        <span className="mb-1 block text-sm font-semibold text-stone-600">재고</span>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              aria-label="재고 1 줄이기"
              disabled={saving || stockNum <= 0}
              onClick={() => step(-1)}
              className="h-12 w-12 shrink-0 rounded-xl bg-stone-100 text-2xl font-black text-stone-700 active:bg-stone-200 disabled:opacity-40"
            >
              −
            </button>
            <input
              aria-label="재고"
              className={`${inputClass(errors.stock)} w-20 shrink-0 text-center tabular-nums`}
              value={draft.stock}
              disabled={saving}
              inputMode="numeric"
              onChange={(e) => onDraft(id, { stock: e.target.value.replace(/[,\s]/g, '') })}
            />
            <button
              type="button"
              aria-label="재고 1 늘리기"
              disabled={saving}
              onClick={() => step(1)}
              className="h-12 w-12 shrink-0 rounded-xl bg-stone-100 text-2xl font-black text-stone-700 active:bg-stone-200 disabled:opacity-40"
            >
              +
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={() => step(10)}
              className="h-12 rounded-xl bg-stone-100 px-3 text-base font-bold text-stone-700 active:bg-stone-200 disabled:opacity-40"
            >
              +10
            </button>
          </div>
          <Button
            variant="danger"
            className="ml-auto"
            disabled={saving || soldOut}
            title="재고를 0으로 바로 저장합니다"
            onClick={() => onSave(id, { name: menu.name, price: menu.price, stock: 0 }, ['stock'], '품절 처리했습니다.')}
          >
            품절 처리
          </Button>
        </div>
      </div>

      {(errors.name || errors.price || errors.stock) && dirty && (
        <ul className="mt-2 space-y-0.5 text-sm font-semibold text-rose-600">
          {[errors.name, errors.price, errors.stock].filter(Boolean).map((m) => (
            <li key={m}>{m}</li>
          ))}
        </ul>
      )}

      <div className="mt-3 flex items-center gap-2 border-t border-dashed border-stone-200 pt-3">
        <p className="min-w-0 flex-1 text-sm" aria-live="polite">
          {result ? (
            <span className={`font-semibold ${result.ok ? 'text-emerald-700' : 'text-rose-700'}`}>
              {result.ok ? '✓ ' : '⚠ '}
              {result.text}
            </span>
          ) : dirty && body ? (
            <span className="text-stone-500">
              저장하면 {won(body.price)} · 재고 {body.stock}개
            </span>
          ) : null}
        </p>
        {dirty && (
          <Button variant="ghost" disabled={saving} onClick={() => onReset(id)}>
            되돌리기
          </Button>
        )}
        <Button
          loading={saving}
          disabled={!dirty || !body}
          onClick={() => body && onSave(id, body, ['name', 'price', 'stock'], '저장했습니다.')}
          className="min-w-24"
        >
          저장
        </Button>
      </div>
    </li>
  )
}
