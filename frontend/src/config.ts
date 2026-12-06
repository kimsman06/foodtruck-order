// 시작할 때 /config.json을 읽는다. 파일이 없거나 mock: true이면 모의 모드로 동작한다.
export interface AppConfig {
  region: string
  apiBase: string
  wsUrl: string
  userPoolId: string
  userPoolClientId: string
  tossClientKey: string
  mock: boolean
}

const MOCK_CONFIG: AppConfig = {
  region: 'ap-northeast-2',
  apiBase: '/api',
  wsUrl: '',
  userPoolId: '',
  userPoolClientId: '',
  tossClientKey: '',
  mock: true,
}

let current: AppConfig | null = null

async function fetchConfig(): Promise<Response> {
  // 개발 서버에서만: public/config.local.json(.gitignore됨)이 있으면 그것을 쓴다.
  // 토스 테스트 키 같은 로컬 확인용 값을 저장소에 올리지 않기 위한 것.
  // VITE_MOCK=1로 띄우면 로컬 설정을 건너뛰고 모의 모드(config.json)로 연다.
  if (import.meta.env.DEV && import.meta.env.VITE_MOCK !== '1') {
    const local = await fetch('/config.local.json', { cache: 'no-store' }).catch(() => null)
    if (local?.ok && local.headers.get('content-type')?.includes('json')) return local
  }
  return fetch('/config.json', { cache: 'no-store' })
}

export async function loadConfig(): Promise<AppConfig> {
  try {
    const res = await fetchConfig()
    if (!res.ok) throw new Error(`config.json ${res.status}`)
    const json = (await res.json()) as Partial<AppConfig>
    current = { ...MOCK_CONFIG, ...json, mock: json.mock !== false }
  } catch (err) {
    console.warn('[config] config.json을 읽지 못해 모의 모드로 시작합니다.', err)
    current = MOCK_CONFIG
  }
  return current
}

export function getConfig(): AppConfig {
  if (!current) throw new Error('loadConfig()가 먼저 호출되어야 합니다.')
  return current
}

export function isMock(): boolean {
  return getConfig().mock
}

/**
 * 토스 클라이언트 키가 설정됐는지. 배포 때 키가 없으면 "UNSET" 같은 자리 값이 오므로,
 * test_ 또는 live_로 시작할 때만 설정된 것으로 본다.
 */
export function isTossConfigured(): boolean {
  return /^(test|live)_/.test(getConfig().tossClientKey ?? '')
}
