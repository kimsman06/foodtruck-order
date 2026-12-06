// 사업자 보드 상단의 작은 조작들: 실시간 연결 표시, 소리 알림 토글, 카드 크기, 최근 주문 수.
import type { ConnectionState } from '../../ws'

const CONN: Record<ConnectionState, { dot: string; text: string; label: string }> = {
  open: { dot: 'bg-emerald-500', text: 'text-emerald-700', label: '실시간 연결됨' },
  connecting: { dot: 'bg-amber-400 animate-pulse', text: 'text-amber-700', label: '연결 중…' },
  reconnecting: { dot: 'bg-amber-400 animate-pulse', text: 'text-amber-700', label: '다시 연결 중…' },
  idle: { dot: 'bg-stone-400', text: 'text-stone-500', label: '실시간 연결 안 됨' },
}

export function ConnectionBadge({ state }: { state: ConnectionState }) {
  const c = CONN[state]
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full bg-white px-3 py-1.5 text-sm font-semibold ring-1 ring-stone-200 ${c.text}`}>
      <span className={`h-2.5 w-2.5 rounded-full ${c.dot}`} aria-hidden />
      {c.label}
    </span>
  )
}

function SwitchKnob({ on }: { on: boolean }) {
  return (
    <span className={`relative inline-flex h-7 w-12 shrink-0 items-center rounded-full transition ${on ? 'bg-brand-500' : 'bg-stone-300'}`}>
      <span className={`absolute h-5 w-5 rounded-full bg-white shadow transition-all ${on ? 'left-6' : 'left-1'}`} />
    </span>
  )
}

const SWITCH_CLASS =
  'inline-flex min-h-11 items-center gap-2 rounded-full bg-white py-1.5 pr-3 pl-1.5 text-sm font-semibold text-stone-700 ring-1 ring-stone-200 disabled:opacity-50'

export function SoundToggle({ enabled, onToggle, supported }: { enabled: boolean; onToggle: () => void; supported: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={enabled}
      onClick={onToggle}
      disabled={!supported}
      title={supported ? '새 주문이 들어오면 띵동 소리를 냅니다' : '이 브라우저는 소리 알림을 지원하지 않습니다'}
      className={SWITCH_CLASS}
    >
      <SwitchKnob on={enabled} />
      <span aria-hidden>{enabled ? '🔔' : '🔕'}</span>
      소리 알림 {enabled ? '켜짐' : '꺼짐'}
    </button>
  )
}

export function CompactToggle({ compact, isAuto, onToggle }: { compact: boolean; isAuto: boolean; onToggle: () => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={compact}
      onClick={onToggle}
      title={isAuto ? '진행 중 주문이 15건을 넘으면 자동으로 작게 보입니다' : '직접 고른 설정을 기억합니다'}
      className={SWITCH_CLASS}
    >
      <SwitchKnob on={compact} />
      카드 작게
      {isAuto && <span className="rounded-full bg-stone-100 px-1.5 text-xs text-stone-500">자동</span>}
    </button>
  )
}

/** 최근 1분 동안 들어온 새 주문 수. 많을수록 눈에 띄게. */
export function RecentOrdersCounter({ count }: { count: number }) {
  const busy = count >= 30
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-sm font-semibold ring-1 ${busy ? 'bg-festa-pink text-white ring-festa-pink' : 'bg-white text-stone-600 ring-stone-200'}`}
      aria-live="off"
    >
      최근 1분 새 주문 <b className={`text-base tabular-nums ${busy ? 'text-white' : 'text-stone-900'}`}>{count}</b>건
    </span>
  )
}
