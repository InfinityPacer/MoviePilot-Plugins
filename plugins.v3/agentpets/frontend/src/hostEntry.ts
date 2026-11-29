import {
  defineComponent,
  h,
  inject,
  onActivated,
  onBeforeUnmount,
  onDeactivated,
  provide,
  ref,
  shallowRef,
  watch,
  type Component,
  type ComponentObjectPropsOptions,
  type PropType,
} from 'vue'
import { isPluginHostSDK, PLUGIN_HOST_SDK_KEY, type PluginHostSDK } from './sdk/moviepilot/v1'
import { AGENT_HOST_KEY, type AgentPetContext, type MoviePilotAgentHost, type PluginApi } from './host'

type Toast = Partial<Record<'success' | 'info' | 'warning' | 'error', (message: string) => unknown>>
type Confirm = (options?: { type?: 'info' | 'warn' | 'error'; title?: string; content?: string }) => Promise<boolean>
interface LegacyHost {
  hostSdk?: unknown
  api?: PluginApi | null
  pluginId?: string
  sourcePluginId?: string
  agent?: MoviePilotAgentHost | null
  pet?: AgentPetContext | null
}
interface LegacyServices {
  agent?: MoviePilotAgentHost | null
  toast?: Toast | null
  confirm?: Confirm | null
}

export function resolveHost(props: LegacyHost, injected: unknown, legacy: LegacyServices = {}) {
  const sdk = isPluginHostSDK(props.hostSdk) ? props.hostSdk : isPluginHostSDK(injected) ? injected : null
  return {
    sdk,
    api: (sdk?.api ?? props.api) as PluginApi | null | undefined,
    pluginId: sdk?.context.pluginId ?? props.pluginId,
    sourcePluginId: sdk?.context.sourcePluginId ?? props.sourcePluginId,
    agent: (sdk?.supports('agent') && sdk.agent ? sdk.agent : (props.agent ?? legacy.agent)) as
      MoviePilotAgentHost | null | undefined,
    pet: (sdk?.supports('agent.pet') && sdk.pet ? sdk.pet : props.pet) as AgentPetContext | null | undefined,
    toast: sdk?.supports('ui.toast') && sdk.ui?.toast ? sdk.ui.toast : legacy.toast,
    confirm: sdk?.supports('ui.confirm') && sdk.ui?.confirm ? sdk.ui.confirm : legacy.confirm,
  }
}
type ResolvedHost = ReturnType<typeof resolveHost>

export function useHostBack(handler: () => boolean) {
  const sdk = inject<PluginHostSDK | null>(PLUGIN_HOST_SDK_KEY, null)
  let remove: (() => void) | undefined
  const clear = () => {
    remove?.()
    remove = undefined
  }
  const bind = () => {
    clear()
    if (sdk?.supports('navigation.back') && sdk.navigation?.onBack) {
      remove = sdk.navigation.onBack(handler)
    }
  }
  bind()
  onActivated(bind)
  onDeactivated(clear)
  onBeforeUnmount(clear)
}

/** Keep the existing editor and stage lifetimes bound to one host identity. */
export function createHostEntry(component: Component) {
  const content = defineComponent({
    inheritAttrs: false,
    props: { owner: { type: Object as PropType<ResolvedHost>, required: true } },
    setup(props, { attrs, slots }) {
      provide(AGENT_HOST_KEY, props.owner.agent ?? null)
      provide(PLUGIN_HOST_SDK_KEY, props.owner.sdk)
      provide('moviepilot:toast', props.owner.toast ?? null)
      provide('moviepilot:confirm', props.owner.confirm ?? null)
      return () => h(component, attrs, slots)
    },
  })
  return defineComponent({
    name: 'AgentPetsHostEntry',
    inheritAttrs: false,
    props: {
      ...(component as { props?: ComponentObjectPropsOptions }).props,
      hostSdk: { type: Object as PropType<PluginHostSDK | null>, default: null },
    },
    setup(props, { attrs, slots }) {
      const injected = inject<unknown>(PLUGIN_HOST_SDK_KEY, null)
      const legacy: LegacyServices = {
        agent: inject(AGENT_HOST_KEY, null),
        toast: inject('moviepilot:toast', null),
        confirm: inject('moviepilot:confirm', null),
      }
      const active = ref(true)
      const identity = ref(0)
      const owner = shallowRef<ResolvedHost>(resolveHost(props, injected, legacy))
      const resolve = () => resolveHost(props, injected, legacy)
      watch(
        () => {
          const host = resolve()
          return [host.sdk, host.api, host.pluginId, host.agent, host.pet, host.toast, host.confirm, active.value]
        },
        () => {
          owner.value = resolve()
          identity.value += 1
        },
        { flush: 'sync' },
      )
      onDeactivated(() => {
        active.value = false
      })
      onActivated(() => {
        active.value = true
      })
      onBeforeUnmount(() => {
        active.value = false
      })
      return () =>
        active.value
          ? h(
              content,
              {
                ...attrs,
                ...props,
                key: identity.value,
                owner: owner.value,
                api: owner.value.api,
                pluginId: owner.value.pluginId,
                sourcePluginId: owner.value.sourcePluginId,
                agent: owner.value.agent,
                pet: owner.value.pet,
              },
              slots,
            )
          : null
    },
  })
}
