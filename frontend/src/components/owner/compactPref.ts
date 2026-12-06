// 카드 작게 보기 설정. 사용자가 고른 값이 있으면 그것을, 없으면 진행 중 주문 수로 자동 결정한다.
import { useCallback, useState } from 'react'

const STORAGE_KEY = 'foodtruck.owner.compact'
/** 이보다 많으면 자동으로 작게 */
const AUTO_ON = 15
/** 자동 모드가 경계에서 깜빡이지 않도록 이 이하로 줄어야 다시 크게 */
const AUTO_OFF = 10

function readSaved(): boolean | null {
  try {
    const v = localStorage.getItem(STORAGE_KEY)
    return v === 'on' ? true : v === 'off' ? false : null
  } catch {
    return null
  }
}

export function useCompactCards(activeCount: number) {
  const [saved, setSaved] = useState<boolean | null>(readSaved)
  const [auto, setAuto] = useState(() => activeCount > AUTO_ON)
  // 렌더 중 파생 상태 조정(React 권장 방식): 이펙트 없이 경계값을 넘을 때만 바꾼다.
  const wantAuto = activeCount > AUTO_ON ? true : activeCount <= AUTO_OFF ? false : auto
  if (wantAuto !== auto) setAuto(wantAuto)

  const compact = saved ?? wantAuto
  const toggle = useCallback(() => {
    const next = !compact
    setSaved(next)
    try {
      localStorage.setItem(STORAGE_KEY, next ? 'on' : 'off')
    } catch {
      // 저장 실패는 무시
    }
  }, [compact])

  return { compact, isAuto: saved === null, toggle }
}
