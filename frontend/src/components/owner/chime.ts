// 새 주문 소리 알림. 소리 파일 없이 Web Audio API(OscillatorNode)로 "띵동" 두 음을 낸다.
// 브라우저 자동재생 정책 때문에 AudioContext는 사용자가 토글을 켜는 클릭 안에서 만들고 resume 한다.
import { useCallback, useEffect, useRef, useState } from 'react'

const STORAGE_KEY = 'foodtruck.owner.sound'
/** 주문이 몰릴 때 소리가 겹쳐 울리지 않도록 최소 간격 */
const MIN_GAP_MS = 2000

type AudioCtor = typeof AudioContext

function audioCtor(): AudioCtor | null {
  if (typeof window === 'undefined') return null
  const w = window as Window & { webkitAudioContext?: AudioCtor }
  return window.AudioContext ?? w.webkitAudioContext ?? null
}

function readSaved(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'on'
  } catch {
    return false
  }
}

function tone(ctx: AudioContext, freq: number, start: number, duration: number) {
  const osc = ctx.createOscillator()
  const gain = ctx.createGain()
  osc.type = 'sine'
  osc.frequency.setValueAtTime(freq, start)
  gain.gain.setValueAtTime(0.0001, start)
  gain.gain.exponentialRampToValueAtTime(0.35, start + 0.02)
  gain.gain.exponentialRampToValueAtTime(0.0001, start + duration)
  osc.connect(gain).connect(ctx.destination)
  osc.start(start)
  osc.stop(start + duration + 0.05)
}

export function useChime() {
  const [enabled, setEnabled] = useState(readSaved)
  const ctxRef = useRef<AudioContext | null>(null)
  const lastAt = useRef(0)
  const supported = audioCtor() !== null

  /** 사용자 제스처 안에서 불러야 한다. */
  const unlock = useCallback(() => {
    const Ctor = audioCtor()
    if (!Ctor) return
    ctxRef.current ??= new Ctor()
    if (ctxRef.current.state === 'suspended') void ctxRef.current.resume()
  }, [])

  const play = useCallback(() => {
    const ctx = ctxRef.current
    if (ctx) {
      if (ctx.state === 'suspended') void ctx.resume()
      const t = ctx.currentTime + 0.02
      tone(ctx, 1046.5, t, 0.45) // 띵 (C6)
      tone(ctx, 784, t + 0.32, 0.7) // 동 (G5)
    }
    try {
      navigator.vibrate?.([180, 90, 180])
    } catch {
      // 진동을 지원하지 않으면 무시
    }
  }, [])

  const toggle = useCallback(() => {
    const next = !enabled
    if (next) {
      unlock()
      setEnabled(true)
      // 켰다는 것을 바로 들려준다.
      setTimeout(play, 50)
    } else {
      setEnabled(false)
    }
    try {
      localStorage.setItem(STORAGE_KEY, next ? 'on' : 'off')
    } catch {
      // 저장 실패는 무시
    }
  }, [enabled, unlock, play])

  // 저장된 설정이 "켜짐"이면 새로고침 뒤 첫 터치 때 소리를 깨운다(자동재생 정책).
  useEffect(() => {
    if (!enabled || ctxRef.current?.state === 'running') return
    const wake = () => unlock()
    window.addEventListener('pointerdown', wake, { once: true })
    window.addEventListener('keydown', wake, { once: true })
    return () => {
      window.removeEventListener('pointerdown', wake)
      window.removeEventListener('keydown', wake)
    }
  }, [enabled, unlock])

  /** 새 주문이 들어왔을 때 부른다. 꺼져 있으면 아무것도 안 하고, 2초에 한 번까지만 울린다. */
  const notify = useCallback(() => {
    if (!enabled) return
    const t = Date.now()
    if (t - lastAt.current < MIN_GAP_MS) return
    lastAt.current = t
    play()
  }, [enabled, play])

  useEffect(
    () => () => {
      void ctxRef.current?.close()
      ctxRef.current = null
    },
    [],
  )

  return { enabled, toggle, notify, supported }
}

