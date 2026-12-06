// 사업자 보드 상단의 작은 조작들: 실시간 연결 표시, 소리 알림 토글.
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

export function SoundToggle({ enabled, onToggle, supported }: { enabled: boolean; onToggle: () => void; supported: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={enabled}
      onClick={onToggle}
      disabled={!supported}
      title={supported ? '새 주문이 들어오면 띵동 소리를 냅니다' : '이 브라우저는 소리 알림을 지원하지 않습니다'}
      className="inline-flex min-h-11 items-center gap-2 rounded-full bg-white py-1.5 pr-3 pl-1.5 text-sm font-semibold text-stone-700 ring-1 ring-stone-200 disabled:opacity-50"
    >
      <span className={`relative inline-flex h-7 w-12 shrink-0 items-center rounded-full transition ${enabled ? 'bg-brand-500' : 'bg-stone-300'}`}>
        <span className={`absolute h-5 w-5 rounded-full bg-white shadow transition-all ${enabled ? 'left-6' : 'left-1'}`} />
      </span>
      <span aria-hidden>{enabled ? '🔔' : '🔕'}</span>
      소리 알림 {enabled ? '켜짐' : '꺼짐'}
    </button>
  )
}
