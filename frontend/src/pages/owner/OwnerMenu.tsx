// /owner/menu 가격과 재고 수정. 바뀐 행만 저장하고, 실시간 재고 변화는 편집 중이 아닌 칸에만 반영한다.
import { useCallback, useEffect, useRef, useState } from 'react'
import { useAuth } from '../../AuthContext'
import { api } from '../../api'
import { MenuRow } from '../../components/owner/MenuRow'
import { type Draft, type RowState, isDirty, mergeServer, newRow, toDraft } from '../../components/owner/menuDraft'
import { EmptyState, ErrorBox, PageLoading, PageTitle } from '../../components/ui'
import { useOnReconnect, useRealtime } from '../../hooks'
import type { MenuUpdate, Truck } from '../../types'

export default function OwnerMenu() {
  const { user } = useAuth()
  const truckId = user?.truckId ?? null
  if (!truckId) {
    return (
      <EmptyState icon="🚚" title="트럭이 연결되지 않은 사업자 계정입니다.">
        운영자에게 계정의 트럭 연결(custom:truckId)을 요청해 주세요.
      </EmptyState>
    )
  }
  return <MenuEditor truckId={truckId} />
}

function MenuEditor({ truckId }: { truckId: string }) {
  const [truck, setTruck] = useState<Truck | null>(null)
  const [rows, setRows] = useState<RowState[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const loadSeq = useRef(0)

  const updateRow = useCallback((menuId: string, fn: (r: RowState) => RowState) => {
    setRows((list) => list.map((r) => (r.menu.menuId === menuId ? fn(r) : r)))
  }, [])

  const reload = useCallback(async () => {
    const seq = ++loadSeq.current
    try {
      const res = await api.getTruckMenus(truckId)
      if (seq !== loadSeq.current) return
      setTruck(res.truck)
      // 다시 읽을 때도 고치고 있던 칸은 지킨다.
      setRows((prev) => {
        const byId = new Map(prev.map((r) => [r.menu.menuId, r]))
        return res.menus.map((m) => {
          const old = byId.get(m.menuId)
          return old ? mergeServer(old, m) : newRow(m)
        })
      })
      setLoadError(null)
    } catch (err) {
      if (seq !== loadSeq.current) return
      setLoadError(err instanceof Error ? err.message : '메뉴를 불러오지 못했습니다.')
    } finally {
      if (seq === loadSeq.current) setLoading(false)
    }
  }, [truckId])

  useEffect(() => {
    void reload()
  }, [reload])

  useOnReconnect(() => void reload())

  useRealtime((msg) => {
    if (msg.type !== 'MENU_STOCK' || msg.truckId !== truckId) return
    updateRow(msg.menuId, (r) => mergeServer(r, { ...r.menu, stock: msg.stock, soldOut: msg.soldOut }))
  })

  const onDraft = useCallback(
    (menuId: string, patch: Partial<Draft>) => updateRow(menuId, (r) => ({ ...r, draft: { ...r.draft, ...patch }, result: undefined })),
    [updateRow],
  )

  const onReset = useCallback(
    (menuId: string) => updateRow(menuId, (r) => ({ ...r, draft: toDraft(r.menu), result: undefined })),
    [updateRow],
  )

  const onSave = useCallback(
    async (menuId: string, body: MenuUpdate, saved: (keyof Draft)[], okText: string) => {
      updateRow(menuId, (r) => ({ ...r, saving: true, result: undefined }))
      try {
        const menu = await api.updateMenu(truckId, menuId, body)
        updateRow(menuId, (r) => ({ ...mergeServer(r, menu, saved), saving: false, result: { ok: true, text: okText } }))
      } catch (err) {
        const text = err instanceof Error ? err.message : '저장하지 못했습니다.'
        updateRow(menuId, (r) => ({ ...r, saving: false, result: { ok: false, text: `저장 실패: ${text}` } }))
      }
    },
    [truckId, updateRow],
  )

  const dirtyCount = rows.filter(isDirty).length

  return (
    <div>
      <PageTitle sub={truck ? `${truck.name} · ${truck.location}` : '가격과 재고를 고치고 행마다 저장하세요.'}>메뉴·재고 관리</PageTitle>

      {loading ? (
        <PageLoading />
      ) : loadError && !truck ? (
        <ErrorBox
          message={loadError}
          onRetry={() => {
            setLoading(true)
            void reload()
          }}
        />
      ) : rows.length === 0 ? (
        <EmptyState icon="🍽️" title="등록된 메뉴가 없습니다.">
          메뉴 추가는 운영자에게 요청해 주세요.
        </EmptyState>
      ) : (
        <>
          {loadError && (
            <div className="mb-3">
              <ErrorBox message={`최신 메뉴를 다시 읽지 못했습니다: ${loadError}`} onRetry={() => void reload()} />
            </div>
          )}
          <p className="mb-3 text-sm text-stone-500">
            재고가 0이면 고객 화면에 품절로 표시됩니다.
            {dirtyCount > 0 && <b className="ml-1 text-brand-700">저장하지 않은 메뉴 {dirtyCount}개</b>}
          </p>
          <ul className="space-y-3">
            {rows.map((r) => (
              <MenuRow key={r.menu.menuId} row={r} onDraft={onDraft} onSave={onSave} onReset={onReset} />
            ))}
          </ul>
        </>
      )}
    </div>
  )
}
