import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { S as SettingsPanel, C as CirvelSaveBar } from './SettingsPanel-CX9YJhZj.js';
import { c as createEmptyStatusViewModel, C as CirvelStage } from './useCirvelState-Bnk0Ao5G.js';
import { S as StatusPanel } from './StatusPanel-Ns29jdyu.js';
import { u as useHostBridge, c as createCirvelApi, _ as _export_sfc } from './layout-DxD7NfLz.js';

const {inject,onActivated,onBeforeMount,onDeactivated,onUnmounted,watch} = await importShared('vue');

function useHostDynamicHeaderTab(options) {
  const injectedReg = inject("registerDynamicHeaderTab", void 0);
  const injectedUnreg = inject("unregisterDynamicHeaderTab", void 0);
  const win = () => typeof window !== "undefined" ? window : null;
  const resolveReg = () => injectedReg ?? win()?.__VUE_INJECT_DYNAMIC_HEADER_TAB__;
  const resolveUnreg = () => injectedUnreg ?? win()?.__VUE_UNINJECT_DYNAMIC_HEADER_TAB__;
  const hasHostHeaderTab = Boolean(resolveReg());
  const ownerId = `cirvel-header:${globalThis.crypto?.randomUUID?.() ?? `${Date.now()}:${Math.random().toString(36).slice(2)}`}`;
  let active = false;
  let boundRoutePath;
  function publish() {
    if (!active) return;
    const register = resolveReg();
    if (!register) return;
    const config = {
      ownerId,
      items: options.items,
      modelValue: options.modelValue.value,
      appendButtons: options.appendButtons,
      routePath: boundRoutePath,
      onUpdateModelValue: (next) => void options.onSelectTab(next)
    };
    register(config);
    if (config.routePath) boundRoutePath = config.routePath;
  }
  const registerNow = () => {
    active = true;
    boundRoutePath = void 0;
    publish();
  };
  const unregisterNow = () => {
    active = false;
    resolveUnreg()?.(boundRoutePath, ownerId);
  };
  watch(options.modelValue, publish);
  onBeforeMount(registerNow);
  onActivated(registerNow);
  onDeactivated(unregisterNow);
  onUnmounted(unregisterNow);
  return { hasHostHeaderTab, syncHeaderTab: publish };
}

const {defineComponent:_defineComponent} = await importShared('vue');

const {unref:_unref,createTextVNode:_createTextVNode,resolveComponent:_resolveComponent,withCtx:_withCtx,createVNode:_createVNode,openBlock:_openBlock,createBlock:_createBlock,createCommentVNode:_createCommentVNode,createElementVNode:_createElementVNode,createElementBlock:_createElementBlock} = await importShared('vue');

const _hoisted_1 = { class: "cv-app-page" };
const _hoisted_2 = {
  key: 0,
  class: "d-flex align-center justify-space-between ga-3 mb-3 px-2"
};
const _hoisted_3 = { class: "d-flex align-center ga-1" };
const _hoisted_4 = {
  key: 1,
  class: "cv-app-page__full"
};
const _hoisted_5 = { class: "cv-app-lower" };
const _hoisted_6 = {
  key: 2,
  class: "cv-app-page__settings"
};
const {computed,onMounted,ref} = await importShared('vue');
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "AppPage",
  props: {
    api: { default: () => ({}) },
    hostSdk: { default: null },
    navKey: { default: "main" },
    pluginId: { default: "Cirvel" },
    sourcePluginId: { default: "" },
    nativeSubscribe: { type: [Function, null], default: null }
  },
  emits: ["action", "saved"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const bridge = useHostBridge(props);
    const cirvelApi = createCirvelApi(bridge.getApi, bridge.getPluginId);
    const activeTab = ref("status");
    const statusRef = ref(null);
    const settingsRef = ref(null);
    const loadedConfig = ref(null);
    const loadingConfig = ref(false);
    const saveBarState = ref({ dirtyCount: 0, saving: false, blockedReason: null, saveError: null });
    const heroSnapshot = computed(() => statusRef.value?.snapshot ?? createEmptyStatusViewModel());
    const { hasHostHeaderTab, syncHeaderTab } = useHostDynamicHeaderTab({
      items: [
        { title: "状态", tab: "status", icon: "mdi-pulse" },
        { title: "设置", tab: "settings", icon: "mdi-cog-outline" }
      ],
      modelValue: activeTab,
      appendButtons: [
        {
          title: "刷新状态",
          icon: "mdi-refresh",
          variant: "text",
          show: computed(() => activeTab.value === "status"),
          loading: computed(() => Boolean(statusRef.value?.refreshing)),
          action: () => statusRef.value?.refresh()
        },
        {
          title: "Cirvel 教程",
          icon: "mdi-book-open-page-variant-outline",
          variant: "text",
          action: () => typeof window !== "undefined" && window.open(
            "https://cirvel.tidewren.com/guide/integrations/#integrations-moviepilot",
            "_blank",
            "noopener,noreferrer"
          )
        }
      ],
      onSelectTab: (next) => switchTab(next)
    });
    async function loadPluginConfig() {
      loadingConfig.value = true;
      try {
        const res = await cirvelApi.getPluginConfig();
        if (res.ok && res.data) loadedConfig.value = res.data;
      } finally {
        loadingConfig.value = false;
      }
    }
    async function switchTab(next) {
      if (next === activeTab.value) return;
      if (activeTab.value === "settings") {
        if (!(await settingsRef.value?.confirmLeaveIfDirty() ?? true)) {
          syncHeaderTab();
          return;
        }
      }
      activeTab.value = next;
      if (next === "settings") void loadPluginConfig();
      else saveBarState.value = { dirtyCount: 0, saving: false, blockedReason: null, saveError: null };
    }
    function handleConfigSaved(payload) {
      loadedConfig.value = { ...payload };
      emit("saved", payload);
      emit("action");
    }
    function scrollToPending() {
      if (typeof document === "undefined" || typeof window === "undefined") return;
      const el = document.getElementById("cv-pending-anchor");
      if (!el) return;
      const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      window.scrollTo({
        top: Math.max(0, window.scrollY + el.getBoundingClientRect().top - 108),
        behavior: reduced ? "auto" : "smooth"
      });
    }
    onMounted(() => void loadPluginConfig());
    return (_ctx, _cache) => {
      const _component_VTab = _resolveComponent("VTab");
      const _component_VTabs = _resolveComponent("VTabs");
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VBtn = _resolveComponent("VBtn");
      return _openBlock(), _createElementBlock("section", _hoisted_1, [
        !_unref(hasHostHeaderTab) ? (_openBlock(), _createElementBlock("div", _hoisted_2, [
          _createVNode(_component_VTabs, {
            "model-value": activeTab.value,
            color: "primary",
            density: "compact",
            "onUpdate:modelValue": _cache[0] || (_cache[0] = ($event) => switchTab($event))
          }, {
            default: _withCtx(() => [
              _createVNode(_component_VTab, {
                value: "status",
                "prepend-icon": "mdi-pulse"
              }, {
                default: _withCtx(() => [..._cache[10] || (_cache[10] = [
                  _createTextVNode("状态", -1)
                ])]),
                _: 1
              }),
              _createVNode(_component_VTab, {
                value: "settings",
                "prepend-icon": "mdi-cog-outline"
              }, {
                default: _withCtx(() => [..._cache[11] || (_cache[11] = [
                  _createTextVNode("设置", -1)
                ])]),
                _: 1
              })
            ]),
            _: 1
          }, 8, ["model-value"]),
          _createElementVNode("div", _hoisted_3, [
            activeTab.value === "status" ? (_openBlock(), _createBlock(_component_VBtn, {
              key: 0,
              "aria-label": "刷新状态",
              color: "default",
              icon: "",
              size: "small",
              variant: "text",
              loading: Boolean(statusRef.value?.refreshing),
              onClick: _cache[1] || (_cache[1] = ($event) => statusRef.value?.refresh())
            }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: "mdi-refresh",
                  size: "18"
                })
              ]),
              _: 1
            }, 8, ["loading"])) : _createCommentVNode("", true),
            _createVNode(_component_VBtn, {
              color: "default",
              href: "https://cirvel.tidewren.com/guide/integrations/#integrations-moviepilot",
              rel: "noopener noreferrer",
              size: "small",
              target: "_blank",
              variant: "text"
            }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: "mdi-book-open-page-variant-outline",
                  size: "16",
                  start: ""
                }),
                _cache[12] || (_cache[12] = _createTextVNode("教程 ", -1))
              ]),
              _: 1
            })
          ])
        ])) : _createCommentVNode("", true),
        activeTab.value === "status" ? (_openBlock(), _createElementBlock("div", _hoisted_4, [
          _createVNode(CirvelStage, {
            "show-brand": false,
            enabled: heroSnapshot.value.enabled,
            connected: heroSnapshot.value.connection.connected,
            "last-message-relative": heroSnapshot.value.connection.lastMessageRelative,
            "server-name": heroSnapshot.value.connection.serverName,
            "plugin-key": heroSnapshot.value.connection.pluginKey,
            stats: heroSnapshot.value.stats,
            "new-arrivals": heroSnapshot.value.newArrivals,
            "pending-decision-count": statusRef.value?.activeDecisionCount ?? 0,
            loading: statusRef.value?.isLoading ?? true,
            error: statusRef.value?.isError ?? false,
            "error-message": statusRef.value?.errorMessage ?? null,
            refreshing: Boolean(statusRef.value?.refreshing),
            "show-settings-entry": "",
            onRefresh: _cache[2] || (_cache[2] = ($event) => statusRef.value?.refresh()),
            onJumpToPending: scrollToPending,
            onOpenSettings: _cache[3] || (_cache[3] = ($event) => switchTab("settings")),
            onCopyFailed: _cache[4] || (_cache[4] = ($event) => _unref(bridge).getToast()?.error?.("未能访问剪贴板，请显示后手动复制"))
          }, null, 8, ["enabled", "connected", "last-message-relative", "server-name", "plugin-key", "stats", "new-arrivals", "pending-decision-count", "loading", "error", "error-message", "refreshing"]),
          _createElementVNode("div", _hoisted_5, [
            _createVNode(StatusPanel, {
              ref_key: "statusRef",
              ref: statusRef,
              api: props.api,
              "host-sdk": props.hostSdk,
              "plugin-id": props.pluginId,
              "show-settings-entry": "",
              "two-column": "",
              "hide-new-arrivals": "",
              "hide-onboarding": "",
              "hide-error-state": "",
              onOpenSettings: _cache[5] || (_cache[5] = ($event) => switchTab("settings")),
              onRefreshed: _cache[6] || (_cache[6] = ($event) => emit("action"))
            }, null, 8, ["api", "host-sdk", "plugin-id"])
          ])
        ])) : (_openBlock(), _createElementBlock("div", _hoisted_6, [
          _createVNode(SettingsPanel, {
            ref_key: "settingsRef",
            ref: settingsRef,
            "initial-config": loadedConfig.value,
            api: props.api,
            "host-sdk": props.hostSdk,
            "plugin-id": props.pluginId,
            loading: loadingConfig.value,
            onSaved: handleConfigSaved,
            "onUpdate:saveState": _cache[7] || (_cache[7] = ($event) => saveBarState.value = $event)
          }, null, 8, ["initial-config", "api", "host-sdk", "plugin-id", "loading"]),
          _createVNode(CirvelSaveBar, {
            mode: "page",
            "dirty-count": saveBarState.value.dirtyCount,
            saving: saveBarState.value.saving,
            blocked: saveBarState.value.blockedReason,
            error: saveBarState.value.saveError,
            onSave: _cache[8] || (_cache[8] = ($event) => settingsRef.value?.commitSave()),
            onDiscard: _cache[9] || (_cache[9] = ($event) => settingsRef.value?.discardChanges())
          }, null, 8, ["dirty-count", "saving", "blocked", "error"])
        ]))
      ]);
    };
  }
});

const AppPage = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-293e673c"]]);

export { AppPage as default };
