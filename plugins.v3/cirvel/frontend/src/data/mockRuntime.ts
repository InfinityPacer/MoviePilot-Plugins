import type { CirvelScenarioId } from '@/types/cirvel'

const STORAGE_KEY = 'cirvel:mock-state'
const CHANGE_EVENT = 'cirvel:mock-state-change'
const VALID_SCENARIOS: ReadonlySet<CirvelScenarioId> = new Set([
  'normal',
  'many-pending',
  'first-install',
  'loading',
  'error',
])

function normalizeScenario(value: unknown): CirvelScenarioId | null {
  if (typeof value === 'string' && VALID_SCENARIOS.has(value as CirvelScenarioId)) {
    return value as CirvelScenarioId
  }
  return null
}

/** 读取当前样张场景：优先 URL ?cirvel_state=，其次 localStorage，默认 many-pending。 */
export function readMockScenario(): CirvelScenarioId {
  if (typeof window === 'undefined') return 'many-pending'
  try {
    const query = new URLSearchParams(window.location.search).get('cirvel_state')
    const fromQuery = normalizeScenario(query)
    if (fromQuery) return fromQuery
    const fromStorage = normalizeScenario(window.localStorage.getItem(STORAGE_KEY))
    if (fromStorage) return fromStorage
  } catch {
    // 忽略受限存储环境。
  }
  return 'many-pending'
}

/** 切换样张场景并同步广播到页面上所有已挂载的 Cirvel 联邦组件。 */
export function setMockScenario(next: CirvelScenarioId): CirvelScenarioId {
  const valid = normalizeScenario(next) ?? 'normal'
  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(STORAGE_KEY, valid)
    } catch {
      // 忽略受限存储环境。
    }
    window.dispatchEvent(new CustomEvent(CHANGE_EVENT, { detail: valid }))
  }
  return valid
}

/** 订阅样张场景切换事件，返回取消函数。 */
export function subscribeMockScenario(listener: (scenario: CirvelScenarioId) => void): () => void {
  if (typeof window === 'undefined') return () => undefined
  const onEvent = (event: Event) => {
    const detail = (event as CustomEvent<unknown>).detail
    const valid = normalizeScenario(detail)
    if (valid) listener(valid)
  }
  const onStorage = (event: StorageEvent) => {
    if (event.key !== STORAGE_KEY) return
    const valid = normalizeScenario(event.newValue)
    if (valid) listener(valid)
  }
  window.addEventListener(CHANGE_EVENT, onEvent)
  window.addEventListener('storage', onStorage)
  return () => {
    window.removeEventListener(CHANGE_EVENT, onEvent)
    window.removeEventListener('storage', onStorage)
  }
}

/** 在 window 上挂载样张状态切换辅助函数，便于样张模式下免刷新切换五种状态。 */
export function installMockWindowHelper(): void {
  if (typeof window === 'undefined') return
  const target = window as unknown as Record<string, unknown>
  target.__cirvelMock = {
    get: readMockScenario,
    set: setMockScenario,
    states: ['normal', 'many-pending', 'first-install', 'loading', 'error'],
  }
}
