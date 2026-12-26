import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { u as useCirvelStatus, M as MediaPoster } from './useCirvelState-DBQMTUBG.js';
import { f as formatMaskedKey, g as getPendingRenderSpec, s as splitBreakablePath, c as clampTitleBeforeYear } from './pendingMeta-C4XwYR15.js';
import { u as useHostBridge, f as formatLastMessageText, c as copyToClipboard, _ as _export_sfc } from './layout-CqIp_R-v.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {unref:_unref,resolveComponent:_resolveComponent,createVNode:_createVNode,normalizeClass:_normalizeClass,withCtx:_withCtx,renderList:_renderList,Fragment:_Fragment,openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,createElementVNode:_createElementVNode,toDisplayString:_toDisplayString,createTextVNode:_createTextVNode,createBlock:_createBlock,vShow:_vShow,withDirectives:_withDirectives,resolveDynamicComponent:_resolveDynamicComponent} = await importShared('vue');

const _hoisted_1 = { class: "cv-status-panel" };
const _hoisted_2 = {
  key: 0,
  class: "cv-stack",
  "aria-busy": "true",
  "aria-label": "正在读取插件状态"
};
const _hoisted_3 = { class: "cv-desc mb-5" };
const _hoisted_4 = {
  key: 2,
  class: "cv-stack"
};
const _hoisted_5 = { class: "cv-alert-inline" };
const _hoisted_6 = { class: "cv-conn-strip__main" };
const _hoisted_7 = { class: "cv-desc cv-conn-strip__msg" };
const _hoisted_8 = ["title"];
const _hoisted_9 = { class: "cv-onboarding-head" };
const _hoisted_10 = { class: "cv-steps" };
const _hoisted_11 = { class: "cv-step" };
const _hoisted_12 = { class: "cv-step__content" };
const _hoisted_13 = { class: "cv-key-box mt-2" };
const _hoisted_14 = { class: "cv-mono cv-key-box__value" };
const _hoisted_15 = { class: "cv-key-box__actions" };
const _hoisted_16 = { class: "cv-step" };
const _hoisted_17 = { class: "cv-step" };
const _hoisted_18 = { class: "cv-onboarding-foot" };
const _hoisted_19 = {
  key: 4,
  id: "cv-pending-anchor",
  class: "cv-section",
  "aria-label": "要处理的事"
};
const _hoisted_20 = {
  key: 0,
  class: "cv-subsection"
};
const _hoisted_21 = { class: "cv-section-head" };
const _hoisted_22 = { class: "cv-section-head__left" };
const _hoisted_23 = { class: "cv-pending-row" };
const _hoisted_24 = { class: "cv-pending-row__body" };
const _hoisted_25 = { class: "cv-pending-row__title" };
const _hoisted_26 = { class: "cv-item-title" };
const _hoisted_27 = { class: "cv-meta cv-num" };
const _hoisted_28 = { class: "cv-desc mt-1" };
const _hoisted_29 = { class: "cv-meta cv-num mt-1" };
const _hoisted_30 = {
  key: 1,
  "aria-hidden": "true"
};
const _hoisted_31 = { class: "cv-pending-row__actions" };
const _hoisted_32 = { class: "pa-2 text-center" };
const _hoisted_33 = ["aria-expanded"];
const _hoisted_34 = { class: "cv-waiting-toggle__left" };
const _hoisted_35 = { class: "cv-desc cv-num" };
const _hoisted_36 = { class: "cv-pending-row" };
const _hoisted_37 = { class: "cv-pending-row__body" };
const _hoisted_38 = { class: "cv-pending-row__title" };
const _hoisted_39 = { class: "cv-item-title" };
const _hoisted_40 = { class: "cv-meta cv-num" };
const _hoisted_41 = { class: "cv-desc mt-1" };
const _hoisted_42 = { class: "cv-meta cv-num mt-1" };
const _hoisted_43 = {
  key: 1,
  "aria-hidden": "true"
};
const _hoisted_44 = { class: "cv-pending-row__actions" };
const _hoisted_45 = {
  key: 5,
  class: "cv-section",
  "aria-label": "最近动态"
};
const _hoisted_46 = { class: "cv-section-head" };
const _hoisted_47 = {
  key: 0,
  class: "cv-meta cv-hide-xs"
};
const _hoisted_48 = {
  key: 1,
  class: "cv-day-groups"
};
const _hoisted_49 = { class: "cv-group-title px-1 cv-num" };
const _hoisted_50 = { class: "cv-activity-copy" };
const _hoisted_51 = { class: "cv-activity-title-line" };
const _hoisted_52 = { class: "cv-item-title" };
const _hoisted_53 = { class: "cv-meta cv-num cv-activity-year" };
const _hoisted_54 = { class: "cv-desc mt-1" };
const _hoisted_55 = { class: "cv-activity-trailing" };
const _hoisted_56 = { class: "cv-meta cv-num" };
const _hoisted_57 = { class: "cv-activity-detail" };
const _hoisted_58 = { class: "cv-activity-detail__inner" };
const _hoisted_59 = {
  key: 0,
  class: "cv-detail-block"
};
const _hoisted_60 = { class: "cv-group-title" };
const _hoisted_61 = { class: "cv-detail-list" };
const _hoisted_62 = {
  key: 1,
  class: "cv-detail-row__text cv-desc"
};
const _hoisted_63 = {
  key: 2,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_64 = {
  key: 1,
  class: "cv-detail-block"
};
const _hoisted_65 = { class: "cv-group-title" };
const _hoisted_66 = { class: "cv-detail-list" };
const _hoisted_67 = { class: "cv-detail-row__text" };
const _hoisted_68 = { class: "cv-item-title cv-detail-kept-title" };
const _hoisted_69 = {
  key: 0,
  class: "cv-desc mt-1"
};
const {computed,ref} = await importShared('vue');

const {useDisplay,useTheme} = await importShared('vuetify');
const DECISION_COLLAPSE_LIMIT = 6;
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "StatusPanel",
  props: {
    api: { default: () => ({}) },
    hostSdk: { default: null },
    pluginId: { default: "Cirvel" },
    nestedInDialog: { type: Boolean, default: false },
    showSettingsEntry: { type: Boolean, default: true },
    hideConnectionBar: { type: Boolean, default: false },
    hideNewArrivals: { type: Boolean, default: false }
  },
  emits: ["openSettings", "refreshed"],
  setup(__props, { expose: __expose, emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const theme = useTheme();
    const display = useDisplay();
    const isDark = computed(() => Boolean(theme.current.value.dark));
    const isNarrow = computed(() => display.smAndDown.value);
    const bridge = useHostBridge(props);
    const {
      snapshot,
      decisionItems,
      waitingItems,
      activeDecisionCount,
      activeWaitingCount,
      isLoading,
      isError,
      errorMessage,
      refreshing,
      busyIds,
      refresh,
      retryPendingItem,
      ignorePendingItem,
      decideReleaseSmall
    } = useCirvelStatus(bridge.getApi, bridge.getPluginId, bridge.getToast);
    const showAllDecisions = ref(false);
    const waitingExpanded = ref(false);
    const expandedActivityIds = ref([]);
    const revealOnboardingKey = ref(false);
    const keyCopied = ref(false);
    let copyTimer;
    const cardVariant = computed(() => props.nestedInDialog ? "flat" : "elevated");
    const cardClass = computed(() => props.nestedInDialog ? "border" : "");
    const visibleDecisionItems = computed(() => {
      if (showAllDecisions.value || decisionItems.value.length <= DECISION_COLLAPSE_LIMIT) {
        return decisionItems.value;
      }
      return decisionItems.value.slice(0, DECISION_COLLAPSE_LIMIT);
    });
    const hiddenDecisionCount = computed(() => Math.max(0, decisionItems.value.length - visibleDecisionItems.value.length));
    const hasAnyPending = computed(() => decisionItems.value.length > 0 || waitingItems.value.length > 0);
    const groupedActivities = computed(() => {
      const groups = [];
      const byDay = /* @__PURE__ */ new Map();
      const source = props.hideNewArrivals ? snapshot.value.activities.filter((item) => item.kind !== "library_new") : snapshot.value.activities;
      for (const item of source) {
        let group = byDay.get(item.dayGroup);
        if (!group) {
          group = { day: item.dayGroup, items: [] };
          byDay.set(item.dayGroup, group);
          groups.push(group);
        }
        group.items.push(item);
      }
      return groups;
    });
    const connectionMessageHint = computed(() => formatLastMessageText(snapshot.value.connection.lastMessageRelative));
    const displayOnboardingKey = computed(() => {
      const raw = snapshot.value.connection.pluginKey;
      if (!raw) return "启用插件后自动生成密钥";
      return formatMaskedKey(raw, revealOnboardingKey.value);
    });
    function formatActivityTitle(item) {
      const limit = isNarrow.value ? 36 : 80;
      return item.year ? clampTitleBeforeYear(item.title, limit) : item.title;
    }
    function hasActivityDetail(item) {
      return item.removed.length > 0 || item.kept.length > 0;
    }
    function isActivityExpanded(id) {
      return expandedActivityIds.value.includes(id);
    }
    function toggleActivity(item) {
      if (!hasActivityDetail(item)) return;
      if (isActivityExpanded(item.id)) {
        expandedActivityIds.value = expandedActivityIds.value.filter((entry) => entry !== item.id);
      } else {
        expandedActivityIds.value = [...expandedActivityIds.value, item.id];
      }
    }
    async function handleCopyOnboardingKey() {
      if (!snapshot.value.connection.pluginKey) return;
      const ok = await copyToClipboard(snapshot.value.connection.pluginKey);
      if (!ok) {
        bridge.getToast()?.error?.("未能访问剪贴板，请展开后手动复制");
        return;
      }
      keyCopied.value = true;
      if (copyTimer) clearTimeout(copyTimer);
      copyTimer = setTimeout(() => {
        keyCopied.value = false;
      }, 1800);
    }
    async function handlePendingAction(item, actionId) {
      switch (actionId) {
        case "retry":
        case "recheck":
          await retryPendingItem(item);
          break;
        case "keep_local":
          await decideReleaseSmall(item, "keep_local");
          break;
        case "force_release": {
          const confirmed = await bridge.confirm({
            type: "warn",
            title: "确认释放本地文件",
            content: `确定后会删掉「${item.title}」本地 ${item.localSizeLabel || "本地"} 的文件与关联种子，网盘版本只有 ${item.cloudSizeLabel || "较小版本"}，删除后无法恢复`,
            confirmText: "仍然释放",
            cancelText: "取消"
          });
          if (confirmed) await decideReleaseSmall(item, "force_release");
          break;
        }
        case "ignore":
          await ignorePendingItem(item);
          break;
      }
    }
    function detailIcon(kind) {
      switch (kind) {
        case "file":
          return "mdi-file-remove";
        case "cloud":
          return "mdi-cloud-off-outline";
        case "torrent":
          return "mdi-download-outline";
        case "history":
          return "mdi-history";
        case "dir":
          return "mdi-folder-remove-outline";
        case "subscribe":
          return "mdi-playlist-check";
        case "summary":
          return "mdi-check-circle-outline";
        case "kept":
          return "mdi-shield-check-outline";
      }
    }
    function isPathLikeDetail(kind) {
      return kind === "file" || kind === "cloud" || kind === "dir";
    }
    async function triggerRefresh() {
      await refresh();
      emit("refreshed");
    }
    __expose({
      refresh: triggerRefresh,
      refreshing,
      snapshot,
      activeDecisionCount,
      isLoading,
      isError
    });
    return (_ctx, _cache) => {
      const _component_VSkeletonLoader = _resolveComponent("VSkeletonLoader");
      const _component_VCard = _resolveComponent("VCard");
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VAvatar = _resolveComponent("VAvatar");
      const _component_VBtn = _resolveComponent("VBtn");
      const _component_VAlert = _resolveComponent("VAlert");
      const _component_VDivider = _resolveComponent("VDivider");
      const _component_VChip = _resolveComponent("VChip");
      const _component_VExpandTransition = _resolveComponent("VExpandTransition");
      return _openBlock(), _createElementBlock("div", _hoisted_1, [
        _unref(isLoading) ? (_openBlock(), _createElementBlock("div", _hoisted_2, [
          _createVNode(_component_VCard, {
            variant: cardVariant.value,
            class: _normalizeClass(["pa-3", cardClass.value])
          }, {
            default: _withCtx(() => [
              _createVNode(_component_VSkeletonLoader, { type: "text" })
            ]),
            _: 1
          }, 8, ["variant", "class"]),
          _createVNode(_component_VCard, {
            variant: cardVariant.value,
            class: _normalizeClass(["pa-2", cardClass.value])
          }, {
            default: _withCtx(() => [
              (_openBlock(), _createElementBlock(_Fragment, null, _renderList(4, (idx) => {
                return _createVNode(_component_VSkeletonLoader, {
                  key: idx,
                  type: "list-item-avatar-two-line"
                });
              }), 64))
            ]),
            _: 1
          }, 8, ["variant", "class"])
        ])) : _unref(isError) ? (_openBlock(), _createBlock(_component_VCard, {
          key: 1,
          variant: cardVariant.value,
          class: _normalizeClass(["pa-8 text-center", cardClass.value]),
          role: "alert"
        }, {
          default: _withCtx(() => [
            _createVNode(_component_VAvatar, {
              color: "error",
              variant: "tonal",
              size: "52",
              rounded: "lg",
              class: "mb-4"
            }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: "mdi-server-network-off",
                  size: "26"
                })
              ]),
              _: 1
            }),
            _cache[6] || (_cache[6] = _createElementVNode("div", { class: "cv-section-title mb-1" }, "暂时无法读取插件状态", -1)),
            _createElementVNode("div", _hoisted_3, _toDisplayString(_unref(errorMessage) || "插件服务可能正在重启，或者网络连接暂时中断"), 1),
            _createVNode(_component_VBtn, {
              color: "primary",
              variant: "flat",
              loading: _unref(refreshing),
              onClick: triggerRefresh
            }, {
              default: _withCtx(() => [..._cache[5] || (_cache[5] = [
                _createTextVNode("重新加载", -1)
              ])]),
              _: 1
            }, 8, ["loading"])
          ]),
          _: 1
        }, 8, ["variant", "class"])) : (_openBlock(), _createElementBlock("div", _hoisted_4, [
          !_unref(snapshot).enabled ? (_openBlock(), _createBlock(_component_VAlert, {
            key: 0,
            type: "info",
            variant: "tonal",
            density: "compact",
            class: "text-body-2"
          }, {
            default: _withCtx(() => [
              _createElementVNode("div", _hoisted_5, [
                _cache[8] || (_cache[8] = _createElementVNode("span", null, "Cirvel 插件当前已停用，需要时可在设置里重新启用", -1)),
                props.showSettingsEntry ? (_openBlock(), _createBlock(_component_VBtn, {
                  key: 0,
                  color: "primary",
                  size: "small",
                  variant: "tonal",
                  onClick: _cache[0] || (_cache[0] = ($event) => emit("openSettings"))
                }, {
                  default: _withCtx(() => [..._cache[7] || (_cache[7] = [
                    _createTextVNode(" 前往设置 ", -1)
                  ])]),
                  _: 1
                })) : _createCommentVNode("", true)
              ])
            ]),
            _: 1
          })) : _createCommentVNode("", true),
          _unref(snapshot).hostCompatWarning ? (_openBlock(), _createBlock(_component_VAlert, {
            key: 1,
            type: "warning",
            variant: "tonal",
            density: "compact",
            class: "text-body-2"
          }, {
            default: _withCtx(() => [
              _createTextVNode(_toDisplayString(_unref(snapshot).hostCompatWarning), 1)
            ]),
            _: 1
          })) : _createCommentVNode("", true),
          _unref(snapshot).connection.connected && !props.hideConnectionBar ? (_openBlock(), _createBlock(_component_VCard, {
            key: 2,
            variant: cardVariant.value,
            class: _normalizeClass(["cv-conn-strip", cardClass.value]),
            "aria-label": "与 Cirvel 的连接"
          }, {
            default: _withCtx(() => [
              _createElementVNode("div", _hoisted_6, [
                _createElementVNode("span", {
                  class: _normalizeClass(["cv-conn-dot", { "cv-conn-dot--dark": isDark.value }]),
                  "aria-hidden": "true"
                }, null, 2),
                _cache[10] || (_cache[10] = _createElementVNode("span", { class: "cv-item-title cv-no-shrink" }, "已连接 Cirvel", -1)),
                connectionMessageHint.value ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                  _cache[9] || (_cache[9] = _createElementVNode("span", { class: "cv-meta cv-no-shrink" }, "·", -1)),
                  _createElementVNode("span", _hoisted_7, _toDisplayString(connectionMessageHint.value), 1)
                ], 64)) : _createCommentVNode("", true)
              ]),
              _unref(snapshot).connection.serverName ? (_openBlock(), _createElementBlock("span", {
                key: 0,
                class: "cv-meta cv-conn-strip__server",
                title: _unref(snapshot).connection.serverName
              }, _toDisplayString(_unref(snapshot).connection.serverName), 9, _hoisted_8)) : _createCommentVNode("", true)
            ]),
            _: 1
          }, 8, ["variant", "class"])) : !_unref(snapshot).connection.connected ? (_openBlock(), _createBlock(_component_VCard, {
            key: 3,
            variant: cardVariant.value,
            class: _normalizeClass(["pa-5", cardClass.value]),
            "aria-label": "连接 Cirvel 引导"
          }, {
            default: _withCtx(() => [
              _createElementVNode("div", _hoisted_9, [
                _createVNode(_component_VAvatar, {
                  color: "primary",
                  variant: "tonal",
                  size: "36",
                  rounded: "lg"
                }, {
                  default: _withCtx(() => [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-link-variant",
                      size: "19"
                    })
                  ]),
                  _: 1
                }),
                _cache[11] || (_cache[11] = _createElementVNode("div", null, [
                  _createElementVNode("div", { class: "cv-section-title" }, "还没收到 Cirvel 的消息"),
                  _createElementVNode("div", { class: "cv-desc mt-1" }, "完成下面三步，Plex 里的入库与删片就会自动同步到这里")
                ], -1))
              ]),
              _createElementVNode("ol", _hoisted_10, [
                _createElementVNode("li", _hoisted_11, [
                  _createVNode(_component_VAvatar, {
                    color: "primary",
                    variant: "tonal",
                    size: "26",
                    class: "cv-num text-caption font-weight-bold"
                  }, {
                    default: _withCtx(() => [..._cache[12] || (_cache[12] = [
                      _createTextVNode("1", -1)
                    ])]),
                    _: 1
                  }),
                  _createElementVNode("div", _hoisted_12, [
                    _cache[13] || (_cache[13] = _createElementVNode("div", { class: "cv-item-title" }, "复制插件密钥", -1)),
                    _cache[14] || (_cache[14] = _createElementVNode("div", { class: "cv-desc mt-1" }, "启用插件时已自动生成密钥，点一下即可复制", -1)),
                    _createElementVNode("div", _hoisted_13, [
                      _createElementVNode("code", _hoisted_14, _toDisplayString(displayOnboardingKey.value), 1),
                      _createElementVNode("div", _hoisted_15, [
                        _unref(snapshot).connection.pluginKey ? (_openBlock(), _createBlock(_component_VBtn, {
                          key: 0,
                          "aria-label": revealOnboardingKey.value ? "隐藏密钥" : "显示密钥",
                          color: "default",
                          icon: "",
                          size: "small",
                          variant: "text",
                          onClick: _cache[1] || (_cache[1] = ($event) => revealOnboardingKey.value = !revealOnboardingKey.value)
                        }, {
                          default: _withCtx(() => [
                            _createVNode(_component_VIcon, {
                              icon: revealOnboardingKey.value ? "mdi-eye-off-outline" : "mdi-eye-outline",
                              size: "18"
                            }, null, 8, ["icon"])
                          ]),
                          _: 1
                        }, 8, ["aria-label"])) : _createCommentVNode("", true),
                        _createVNode(_component_VBtn, {
                          color: "primary",
                          size: "small",
                          variant: "flat",
                          disabled: !_unref(snapshot).connection.pluginKey,
                          onClick: handleCopyOnboardingKey
                        }, {
                          default: _withCtx(() => [
                            _createVNode(_component_VIcon, {
                              icon: keyCopied.value ? "mdi-check" : "mdi-content-copy",
                              size: "15",
                              start: ""
                            }, null, 8, ["icon"]),
                            _createTextVNode(" " + _toDisplayString(keyCopied.value ? "已复制" : "复制密钥"), 1)
                          ]),
                          _: 1
                        }, 8, ["disabled"])
                      ])
                    ])
                  ])
                ]),
                _createElementVNode("li", _hoisted_16, [
                  _createVNode(_component_VAvatar, {
                    color: "primary",
                    variant: "tonal",
                    size: "26",
                    class: "cv-num text-caption font-weight-bold"
                  }, {
                    default: _withCtx(() => [..._cache[15] || (_cache[15] = [
                      _createTextVNode("2", -1)
                    ])]),
                    _: 1
                  }),
                  _cache[16] || (_cache[16] = _createElementVNode("div", { class: "cv-step__content" }, [
                    _createElementVNode("div", { class: "cv-item-title" }, "在 Cirvel 填写地址与密钥"),
                    _createElementVNode("div", { class: "cv-desc mt-1" }, " 打开 Cirvel 侧栏的集成，进入 MoviePilot 页面，填入 MoviePilot 的访问地址和上面的密钥 ")
                  ], -1))
                ]),
                _createElementVNode("li", _hoisted_17, [
                  _createVNode(_component_VAvatar, {
                    color: "primary",
                    variant: "tonal",
                    size: "26",
                    class: "cv-num text-caption font-weight-bold"
                  }, {
                    default: _withCtx(() => [..._cache[17] || (_cache[17] = [
                      _createTextVNode("3", -1)
                    ])]),
                    _: 1
                  }),
                  _cache[18] || (_cache[18] = _createElementVNode("div", { class: "cv-step__content" }, [
                    _createElementVNode("div", { class: "cv-item-title" }, "测试连接并按需开启功能"),
                    _createElementVNode("div", { class: "cv-desc mt-1" }, "测试连通后这里会自动更新状态，再回插件设置打开需要的功能")
                  ], -1))
                ])
              ]),
              _createVNode(_component_VDivider, { class: "my-4" }),
              _createElementVNode("div", _hoisted_18, [
                _cache[20] || (_cache[20] = _createElementVNode("span", { class: "cv-meta cv-pretty" }, " 联动清理、删除网盘文件、释放本地和通知默认关闭，没打开前不会删除任何文件 ", -1)),
                props.showSettingsEntry ? (_openBlock(), _createBlock(_component_VBtn, {
                  key: 0,
                  color: "primary",
                  size: "small",
                  variant: "tonal",
                  onClick: _cache[2] || (_cache[2] = ($event) => emit("openSettings"))
                }, {
                  default: _withCtx(() => [..._cache[19] || (_cache[19] = [
                    _createTextVNode(" 前往设置 ", -1)
                  ])]),
                  _: 1
                })) : _createCommentVNode("", true)
              ])
            ]),
            _: 1
          }, 8, ["variant", "class"])) : _createCommentVNode("", true),
          hasAnyPending.value ? (_openBlock(), _createElementBlock("section", _hoisted_19, [
            _unref(decisionItems).length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_20, [
              _createElementVNode("div", _hoisted_21, [
                _createElementVNode("div", _hoisted_22, [
                  _cache[21] || (_cache[21] = _createElementVNode("h2", { class: "cv-section-title" }, "要你决定", -1)),
                  _createVNode(_component_VChip, {
                    size: "x-small",
                    variant: "tonal",
                    color: "warning",
                    class: "cv-num font-weight-bold"
                  }, {
                    default: _withCtx(() => [
                      _createTextVNode(_toDisplayString(_unref(activeDecisionCount)), 1)
                    ]),
                    _: 1
                  })
                ]),
                _cache[22] || (_cache[22] = _createElementVNode("span", { class: "cv-meta cv-hide-xs" }, "确认前不会自动删除文件", -1))
              ]),
              _createVNode(_component_VCard, {
                variant: cardVariant.value,
                class: _normalizeClass(cardClass.value)
              }, {
                default: _withCtx(() => [
                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(visibleDecisionItems.value, (item, idx) => {
                    return _openBlock(), _createElementBlock(_Fragment, {
                      key: item.id
                    }, [
                      idx > 0 ? (_openBlock(), _createBlock(_component_VDivider, { key: 0 })) : _createCommentVNode("", true),
                      _createElementVNode("article", _hoisted_23, [
                        _createVNode(_component_VAvatar, {
                          color: _unref(getPendingRenderSpec)(item).tone,
                          variant: "tonal",
                          size: "34",
                          rounded: "lg",
                          class: "mt-1"
                        }, {
                          default: _withCtx(() => [
                            _createVNode(_component_VIcon, {
                              icon: _unref(getPendingRenderSpec)(item).icon,
                              size: "18"
                            }, null, 8, ["icon"])
                          ]),
                          _: 2
                        }, 1032, ["color"]),
                        _createElementVNode("div", _hoisted_24, [
                          _createElementVNode("div", _hoisted_25, [
                            _createElementVNode("span", _hoisted_26, _toDisplayString(item.title), 1),
                            item.subtitle ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                              _cache[23] || (_cache[23] = _createTextVNode(_toDisplayString(" "), -1)),
                              _createElementVNode("span", _hoisted_27, _toDisplayString(item.subtitle), 1)
                            ], 64)) : _createCommentVNode("", true)
                          ]),
                          _createElementVNode("div", _hoisted_28, _toDisplayString(item.reason), 1),
                          _createElementVNode("div", _hoisted_29, [
                            item.meta ? (_openBlock(), _createElementBlock("span", {
                              key: 0,
                              class: _normalizeClass({ "cv-mono": item.metaIsPath })
                            }, [
                              (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(item.meta), (part, pIdx) => {
                                return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                  _createTextVNode(_toDisplayString(part), 1),
                                  _cache[24] || (_cache[24] = _createElementVNode("wbr", null, null, -1))
                                ], 64);
                              }), 128))
                            ], 2)) : _createCommentVNode("", true),
                            item.meta && item.timeLabel ? (_openBlock(), _createElementBlock("span", _hoisted_30, " · ")) : _createCommentVNode("", true),
                            _createElementVNode("span", null, _toDisplayString(item.timeLabel), 1)
                          ])
                        ]),
                        _createElementVNode("div", _hoisted_31, [
                          (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(getPendingRenderSpec)(item).actions, (action) => {
                            return _openBlock(), _createBlock(_component_VBtn, {
                              key: action.id,
                              color: action.variant === "tonal" ? "primary" : action.variant === "danger-text" ? "error" : "default",
                              variant: action.variant === "tonal" ? "tonal" : "text",
                              size: "small",
                              loading: _unref(busyIds).includes(item.id),
                              disabled: _unref(busyIds).includes(item.id),
                              onClick: ($event) => handlePendingAction(item, action.id)
                            }, {
                              default: _withCtx(() => [
                                _createTextVNode(_toDisplayString(action.label), 1)
                              ]),
                              _: 2
                            }, 1032, ["color", "variant", "loading", "disabled", "onClick"]);
                          }), 128))
                        ])
                      ])
                    ], 64);
                  }), 128)),
                  hiddenDecisionCount.value > 0 || showAllDecisions.value ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                    _createVNode(_component_VDivider),
                    _createElementVNode("div", _hoisted_32, [
                      _createVNode(_component_VBtn, {
                        color: "default",
                        variant: "text",
                        size: "small",
                        block: "",
                        onClick: _cache[3] || (_cache[3] = ($event) => showAllDecisions.value = !showAllDecisions.value)
                      }, {
                        default: _withCtx(() => [
                          _createTextVNode(_toDisplayString(showAllDecisions.value ? "收起部分待办" : `展开其余 ${hiddenDecisionCount.value} 项`) + " ", 1),
                          _createVNode(_component_VIcon, {
                            icon: showAllDecisions.value ? "mdi-chevron-up" : "mdi-chevron-down",
                            size: "16",
                            end: ""
                          }, null, 8, ["icon"])
                        ]),
                        _: 1
                      })
                    ])
                  ], 64)) : _createCommentVNode("", true)
                ]),
                _: 1
              }, 8, ["variant", "class"])
            ])) : _createCommentVNode("", true),
            _unref(waitingItems).length > 0 ? (_openBlock(), _createBlock(_component_VCard, {
              key: 1,
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("button", {
                  type: "button",
                  class: "cv-waiting-toggle",
                  "aria-expanded": waitingExpanded.value,
                  onClick: _cache[4] || (_cache[4] = ($event) => waitingExpanded.value = !waitingExpanded.value)
                }, [
                  _createElementVNode("div", _hoisted_34, [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-clock-outline",
                      size: "18",
                      class: "text-medium-emphasis"
                    }),
                    _createElementVNode("span", _hoisted_35, _toDisplayString(waitingExpanded.value ? `等条件恢复，会自动继续（${_unref(activeWaitingCount)} 项）` : `${_unref(activeWaitingCount)} 项在等，会自动继续`), 1)
                  ]),
                  _createVNode(_component_VIcon, {
                    icon: "mdi-chevron-down",
                    size: "18",
                    class: _normalizeClass(["cv-chevron text-medium-emphasis", { "cv-chevron--open": waitingExpanded.value }])
                  }, null, 8, ["class"])
                ], 8, _hoisted_33),
                _createVNode(_component_VExpandTransition, null, {
                  default: _withCtx(() => [
                    _withDirectives(_createElementVNode("div", null, [
                      (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(waitingItems), (item) => {
                        return _openBlock(), _createElementBlock(_Fragment, {
                          key: item.id
                        }, [
                          _createVNode(_component_VDivider),
                          _createElementVNode("article", _hoisted_36, [
                            _createVNode(_component_VAvatar, {
                              color: _unref(getPendingRenderSpec)(item).tone,
                              variant: "tonal",
                              size: "34",
                              rounded: "lg",
                              class: "mt-1"
                            }, {
                              default: _withCtx(() => [
                                _createVNode(_component_VIcon, {
                                  icon: _unref(getPendingRenderSpec)(item).icon,
                                  size: "18"
                                }, null, 8, ["icon"])
                              ]),
                              _: 2
                            }, 1032, ["color"]),
                            _createElementVNode("div", _hoisted_37, [
                              _createElementVNode("div", _hoisted_38, [
                                _createElementVNode("span", _hoisted_39, _toDisplayString(item.title), 1),
                                item.subtitle ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                                  _cache[25] || (_cache[25] = _createTextVNode(_toDisplayString(" "), -1)),
                                  _createElementVNode("span", _hoisted_40, _toDisplayString(item.subtitle), 1)
                                ], 64)) : _createCommentVNode("", true)
                              ]),
                              _createElementVNode("div", _hoisted_41, _toDisplayString(item.reason), 1),
                              _createElementVNode("div", _hoisted_42, [
                                item.meta ? (_openBlock(), _createElementBlock("span", {
                                  key: 0,
                                  class: _normalizeClass({ "cv-mono": item.metaIsPath })
                                }, [
                                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(item.meta), (part, pIdx) => {
                                    return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                      _createTextVNode(_toDisplayString(part), 1),
                                      _cache[26] || (_cache[26] = _createElementVNode("wbr", null, null, -1))
                                    ], 64);
                                  }), 128))
                                ], 2)) : _createCommentVNode("", true),
                                item.meta && item.timeLabel ? (_openBlock(), _createElementBlock("span", _hoisted_43, " · ")) : _createCommentVNode("", true),
                                _createElementVNode("span", null, _toDisplayString(item.timeLabel), 1)
                              ])
                            ]),
                            _createElementVNode("div", _hoisted_44, [
                              (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(getPendingRenderSpec)(item).actions, (action) => {
                                return _openBlock(), _createBlock(_component_VBtn, {
                                  key: action.id,
                                  color: action.variant === "tonal" ? "primary" : "default",
                                  variant: action.variant === "tonal" ? "tonal" : "text",
                                  size: "small",
                                  loading: _unref(busyIds).includes(item.id),
                                  disabled: _unref(busyIds).includes(item.id),
                                  onClick: ($event) => handlePendingAction(item, action.id)
                                }, {
                                  default: _withCtx(() => [
                                    _createTextVNode(_toDisplayString(action.label), 1)
                                  ]),
                                  _: 2
                                }, 1032, ["color", "variant", "loading", "disabled", "onClick"]);
                              }), 128))
                            ])
                          ])
                        ], 64);
                      }), 128))
                    ], 512), [
                      [_vShow, waitingExpanded.value]
                    ])
                  ]),
                  _: 1
                })
              ]),
              _: 1
            }, 8, ["variant", "class"])) : _createCommentVNode("", true)
          ])) : _createCommentVNode("", true),
          _unref(snapshot).connection.connected || groupedActivities.value.length > 0 ? (_openBlock(), _createElementBlock("section", _hoisted_45, [
            _createElementVNode("div", _hoisted_46, [
              _cache[27] || (_cache[27] = _createElementVNode("h2", { class: "cv-section-title" }, "最近动态", -1)),
              groupedActivities.value.length > 0 ? (_openBlock(), _createElementBlock("span", _hoisted_47, "有明细的条目可点开查看")) : _createCommentVNode("", true)
            ]),
            groupedActivities.value.length === 0 ? (_openBlock(), _createBlock(_component_VCard, {
              key: 0,
              variant: cardVariant.value,
              class: _normalizeClass(["pa-8 text-center text-medium-emphasis", cardClass.value])
            }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: "mdi-history",
                  size: "24",
                  class: "mb-2"
                }),
                _cache[28] || (_cache[28] = _createElementVNode("div", { class: "cv-desc" }, "最近还没有入库、清理或释放记录", -1))
              ]),
              _: 1
            }, 8, ["variant", "class"])) : (_openBlock(), _createElementBlock("div", _hoisted_48, [
              (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(groupedActivities.value, (group) => {
                return _openBlock(), _createElementBlock("div", {
                  key: group.day,
                  class: "cv-day-group"
                }, [
                  _createElementVNode("div", _hoisted_49, _toDisplayString(group.day), 1),
                  _createVNode(_component_VCard, {
                    variant: cardVariant.value,
                    class: _normalizeClass(cardClass.value)
                  }, {
                    default: _withCtx(() => [
                      (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(group.items, (item, idx) => {
                        return _openBlock(), _createElementBlock(_Fragment, {
                          key: item.id
                        }, [
                          idx > 0 ? (_openBlock(), _createBlock(_component_VDivider, { key: 0 })) : _createCommentVNode("", true),
                          _createElementVNode("div", null, [
                            (_openBlock(), _createBlock(_resolveDynamicComponent(hasActivityDetail(item) ? "button" : "div"), {
                              type: hasActivityDetail(item) ? "button" : void 0,
                              class: _normalizeClass(["cv-activity-trigger", { "cv-activity-trigger--static": !hasActivityDetail(item) }]),
                              "aria-expanded": hasActivityDetail(item) ? isActivityExpanded(item.id) : void 0,
                              onClick: ($event) => toggleActivity(item)
                            }, {
                              default: _withCtx(() => [
                                _createVNode(MediaPoster, {
                                  kind: item.visualKind,
                                  src: item.posterUrl,
                                  alt: item.title,
                                  "media-type": item.mediaType,
                                  "batch-count": item.batchCount,
                                  size: "md"
                                }, null, 8, ["kind", "src", "alt", "media-type", "batch-count"]),
                                _createElementVNode("div", _hoisted_50, [
                                  _createElementVNode("div", _hoisted_51, [
                                    _createElementVNode("span", _hoisted_52, _toDisplayString(formatActivityTitle(item)), 1),
                                    item.year ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                                      _cache[29] || (_cache[29] = _createTextVNode(_toDisplayString(" "), -1)),
                                      _createElementVNode("span", _hoisted_53, _toDisplayString(item.year), 1)
                                    ], 64)) : _createCommentVNode("", true),
                                    item.freedLabel ? (_openBlock(), _createBlock(_component_VChip, {
                                      key: 1,
                                      size: "x-small",
                                      variant: "tonal",
                                      color: "primary",
                                      class: "cv-num cv-activity-chip"
                                    }, {
                                      default: _withCtx(() => [
                                        _createTextVNode(_toDisplayString(item.freedLabel), 1)
                                      ]),
                                      _: 2
                                    }, 1024)) : _createCommentVNode("", true)
                                  ]),
                                  _createElementVNode("div", _hoisted_54, _toDisplayString(item.summary), 1)
                                ]),
                                _createElementVNode("div", _hoisted_55, [
                                  _createElementVNode("span", _hoisted_56, _toDisplayString(item.timeLabel), 1),
                                  hasActivityDetail(item) ? (_openBlock(), _createBlock(_component_VIcon, {
                                    key: 0,
                                    icon: "mdi-chevron-down",
                                    size: "18",
                                    class: _normalizeClass(["cv-chevron text-medium-emphasis", { "cv-chevron--open": isActivityExpanded(item.id) }])
                                  }, null, 8, ["class"])) : _createCommentVNode("", true)
                                ])
                              ]),
                              _: 2
                            }, 1032, ["type", "class", "aria-expanded", "onClick"])),
                            hasActivityDetail(item) ? (_openBlock(), _createBlock(_component_VExpandTransition, { key: 0 }, {
                              default: _withCtx(() => [
                                _withDirectives(_createElementVNode("div", _hoisted_57, [
                                  _createVNode(_component_VDivider),
                                  _createElementVNode("div", _hoisted_58, [
                                    item.removed.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_59, [
                                      _createElementVNode("div", _hoisted_60, _toDisplayString(item.detailHeading || "已清理"), 1),
                                      _createElementVNode("ul", _hoisted_61, [
                                        (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(item.removed, (entry, eIdx) => {
                                          return _openBlock(), _createElementBlock("li", {
                                            key: eIdx,
                                            class: "cv-detail-row"
                                          }, [
                                            _createVNode(_component_VIcon, {
                                              icon: detailIcon(entry.kind),
                                              size: "15",
                                              class: "cv-detail-row__icon text-medium-emphasis"
                                            }, null, 8, ["icon"]),
                                            isPathLikeDetail(entry.kind) || entry.kind === "torrent" ? (_openBlock(), _createElementBlock("span", {
                                              key: 0,
                                              class: _normalizeClass(["cv-detail-row__text", isPathLikeDetail(entry.kind) ? "cv-mono cv-meta" : "cv-desc"])
                                            }, [
                                              (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(entry.label), (part, pIdx) => {
                                                return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                                  _createTextVNode(_toDisplayString(part), 1),
                                                  _cache[30] || (_cache[30] = _createElementVNode("wbr", null, null, -1))
                                                ], 64);
                                              }), 128))
                                            ], 2)) : (_openBlock(), _createElementBlock("span", _hoisted_62, _toDisplayString(entry.label), 1)),
                                            entry.meta ? (_openBlock(), _createElementBlock("span", _hoisted_63, _toDisplayString(entry.meta), 1)) : _createCommentVNode("", true)
                                          ]);
                                        }), 128))
                                      ])
                                    ])) : _createCommentVNode("", true),
                                    item.kept.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_64, [
                                      _createElementVNode("div", _hoisted_65, _toDisplayString(item.removed.length === 0 ? "未清理原因" : "已保留与原因"), 1),
                                      _createElementVNode("ul", _hoisted_66, [
                                        (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(item.kept, (entry, kIdx) => {
                                          return _openBlock(), _createElementBlock("li", {
                                            key: kIdx,
                                            class: "cv-detail-row"
                                          }, [
                                            _createVNode(_component_VIcon, {
                                              icon: "mdi-shield-check-outline",
                                              size: "15",
                                              color: "success",
                                              class: "cv-detail-row__icon"
                                            }),
                                            _createElementVNode("div", _hoisted_67, [
                                              _createElementVNode("div", _hoisted_68, [
                                                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(entry.label), (part, pIdx) => {
                                                  return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                                    _createTextVNode(_toDisplayString(part), 1),
                                                    _cache[31] || (_cache[31] = _createElementVNode("wbr", null, null, -1))
                                                  ], 64);
                                                }), 128))
                                              ]),
                                              entry.reason ? (_openBlock(), _createElementBlock("div", _hoisted_69, _toDisplayString(entry.reason), 1)) : _createCommentVNode("", true)
                                            ])
                                          ]);
                                        }), 128))
                                      ])
                                    ])) : _createCommentVNode("", true)
                                  ])
                                ], 512), [
                                  [_vShow, isActivityExpanded(item.id)]
                                ])
                              ]),
                              _: 2
                            }, 1024)) : _createCommentVNode("", true)
                          ])
                        ], 64);
                      }), 128))
                    ]),
                    _: 2
                  }, 1032, ["variant", "class"])
                ]);
              }), 128))
            ]))
          ])) : _createCommentVNode("", true)
        ]))
      ]);
    };
  }
});

const StatusPanel = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-9fc6ea8a"]]);

export { StatusPanel as S };
