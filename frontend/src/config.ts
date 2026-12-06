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

export async function loadConfig(): Promise<AppConfig> {
  try {
    const res = await fetch('/config.json', { cache: 'no-store' })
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
