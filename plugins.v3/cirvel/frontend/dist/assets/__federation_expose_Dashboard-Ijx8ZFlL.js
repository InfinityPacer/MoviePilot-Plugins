import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { b as buildOverviewSummary, u as useCirvelStatus, P as PosterCollage, f as fallbackStageStillUrl } from './useCirvelState-CzVmTdG4.js';
import { f as formatLastMessageText, b as formatBytes, u as useHostBridge, C as CirvelMark, a as CirvelWordmark, e as ensureSentencePeriod, d as buildCollageKey, _ as _export_sfc } from './layout-C6pHd3Z8.js';

function resolveDashboardBadge(snapshot, activeDecisionCount, isError) {
  if (isError) return { label: "读取失败", tone: "error" };
  if (!snapshot.enabled) return { label: "已停用", tone: "warning" };
  if (!snapshot.connection.connected) return { label: "待连接", tone: "neutral" };
  if (activeDecisionCount > 0) return { label: `${activeDecisionCount} 项待处理`, tone: "warning" };
  if (snapshot.servers.some((s) => s.hasError)) return { label: "服务异常", tone: "error" };
  return { label: "已连接", tone: "success" };
}
function resolveDashboardNotice(snapshot, decisionItems, activeDecisionCount) {
  if (!snapshot.enabled || !snapshot.connection.connected) return null;
  if (decisionItems.length > 0) {
    const first = decisionItems[0];
    const text = decisionItems.length > 1 ? `${activeDecisionCount} 件事等你决定 · ${first.title}` : first.title;
    return { tone: "warning", text };
  }
  if (snapshot.serverNotices.length > 0) {
    const first = snapshot.serverNotices[0];
    return { tone: first.tone === "error" ? "error" : "warning", text: first.title };
  }
  return null;
}
function buildStandbyNote(vm) {
  const parts = [];
  if (vm.capabilities.transferRefreshEnabled || vm.capabilities.subscribeBackfillEnabled) {
    parts.push("整理完成后自动局部刷新媒体库并补齐订阅进度");
  }
  if (vm.capabilities.linkedCleanupEnabled || vm.capabilities.cloudDeleteEnabled || vm.capabilities.cloudStrmRemoveEnabled) {
    parts.push("删片时按已配置的规则联动清理对应文件");
  }
  if (vm.releaseLocal.enabled) {
    parts.push(
      vm.releaseLocal.confirmed ? "做种期满且网盘 STRM 可用时自动释放本地副本" : "确认释放清单后自动腾出本地空间"
    );
  }
  if (parts.length === 0) {
    const hasNotify = vm.capabilities.ingestNotifyEnabled || vm.capabilities.playNotifyEnabled || vm.capabilities.deleteNotifyEnabled || vm.capabilities.alertNotifyEnabled;
    if (hasNotify) return "收到 Cirvel 推送事件后自动通过 MoviePilot 通知渠道发送提醒。";
    return "可在插件设置中按需开启入库刷新、联动清理或释放本地。";
  }
  return `${parts.join("，")}。`;
}
function resolveDashboardServerLabel(snapshot) {
  const { connection, servers, enabled } = snapshot;
  if (!enabled) return "插件已停用";
  if (!connection.connected) return "尚未连接 Cirvel";
  const primaryName = (connection.serverName || servers[0]?.name || "").trim();
  if (servers.length > 1 && primaryName) {
    return `${primaryName} 等 ${servers.length} 台`;
  }
  if (primaryName) return primaryName;
  return "Cirvel 已就绪";
}
function formatDisconnectedServerHint(snapshot) {
  if (snapshot.servers.length === 0) return "等待 Cirvel 首次连接";
  const name = snapshot.servers[0].name.trim();
  if (!name) return "等待 Cirvel 首次连接";
  return snapshot.servers.length > 1 ? `已检测到 ${name} 等 ${snapshot.servers.length} 台` : `已检测到 ${name}`;
}
function formatArrivalMeta(item) {
  const typeLabel = item.mediaType === "tv" ? "剧集" : item.mediaType === "movie" ? "电影" : "";
  const cleanedSpec = (item.specLabel || "").replace(/^已入库(?:剧集)?(?:\s*[·・]\s*)?/, "").trim();
  return [item.year ? String(item.year) : "", typeLabel, cleanedSpec].filter(Boolean).join(" · ");
}
function formatArrivalOverview(item, totalFreed, primaryNotice) {
  if (primaryNotice) return `${primaryNotice.text}。`;
  const timeText = /[0-9A-Za-z]$/.test(item.timeLabel) ? `${item.timeLabel} 入库` : `${item.timeLabel}入库`;
  const countPrefix = item.itemCount && item.itemCount > 1 ? `本次共入库 ${item.itemCount} 部` : `${timeText} Plex`;
  return totalFreed ? `${countPrefix} · 累计已腾出 ${totalFreed} 本地空间` : countPrefix;
}
function buildArrivalSlides(snapshot, primaryNotice, limit = 5) {
  const totalFreed = snapshot.stats.totalFreedBytes > 0 ? formatBytes(snapshot.stats.totalFreedBytes) : "";
  return snapshot.newArrivals.slice(0, limit).map((item) => ({
    id: item.id,
    title: item.title,
    meta: formatArrivalMeta(item),
    overview: formatArrivalOverview(item, totalFreed, primaryNotice),
    backdropUrl: item.stageBackdropUrl || item.cardBackdropUrl,
    backdropFallbackUrl: item.stageBackdropFallbackUrl || item.cardBackdropFallbackUrl,
    collagePosters: item.collagePosters
  }));
}
function buildDashboardViewModel(snapshot, decisionItems, activeDecisionCount, isError) {
  const overview = buildOverviewSummary(snapshot);
  const serverLabel = resolveDashboardServerLabel(snapshot);
  const badge = resolveDashboardBadge(snapshot, activeDecisionCount, isError);
  const primaryNotice = resolveDashboardNotice(snapshot, decisionItems, activeDecisionCount);
  const lastContactText = formatLastMessageText(snapshot.connection.lastMessageRelative);
  const slides = buildArrivalSlides(snapshot, primaryNotice, 5);
  const standbyNote = buildStandbyNote(snapshot);
  const disconnectedHint = formatDisconnectedServerHint(snapshot);
  return {
    overview,
    serverLabel,
    badge,
    primaryNotice,
    lastContactText,
    slides,
    standbyNote,
    disconnectedHint
  };
}

const {defineComponent:_defineComponent} = await importShared('vue');

const {unref:_unref,resolveComponent:_resolveComponent,openBlock:_openBlock,createBlock:_createBlock,createCommentVNode:_createCommentVNode,renderList:_renderList,Fragment:_Fragment,createElementBlock:_createElementBlock,normalizeClass:_normalizeClass,createElementVNode:_createElementVNode,withCtx:_withCtx,createVNode:_createVNode,toDisplayString:_toDisplayString,withModifiers:_withModifiers,withKeys:_withKeys} = await importShared('vue');

const _hoisted_1 = {
  class: "cv-cinema-bg",
  "aria-hidden": "true"
};
const _hoisted_2 = ["src", "onError"];
const _hoisted_3 = {
  key: 1,
  class: "cv-cinema-bg",
  "aria-hidden": "true"
};
const _hoisted_4 = ["src"];
const _hoisted_5 = { class: "cv-cinema-topbar" };
const _hoisted_6 = { class: "cv-cinema-pill cv-cinema-pill--brand" };
const _hoisted_7 = { class: "text-truncate" };
const _hoisted_8 = {
  key: 2,
  class: "cv-cinema-content",
  role: "alert"
};
const _hoisted_9 = { class: "cv-cinema-overview" };
const _hoisted_10 = ["disabled"];
const _hoisted_11 = {
  key: 3,
  class: "cv-cinema-content"
};
const _hoisted_12 = {
  key: 4,
  class: "cv-cinema-content"
};
const _hoisted_13 = { class: "cv-cinema-meta cv-num" };
const _hoisted_14 = {
  key: 5,
  class: "cv-cinema-content"
};
const _hoisted_15 = { class: "cv-cinema-title" };
const _hoisted_16 = {
  key: 0,
  class: "cv-cinema-meta cv-num"
};
const _hoisted_17 = { class: "cv-cinema-overview cv-num" };
const _hoisted_18 = {
  key: 6,
  class: "cv-cinema-content"
};
const _hoisted_19 = { class: "cv-cinema-title cv-num" };
const _hoisted_20 = {
  key: 0,
  class: "cv-cinema-meta cv-num"
};
const _hoisted_21 = { class: "cv-cinema-overview" };
const _hoisted_22 = ["aria-label", "aria-current", "onClick"];
const {computed,onBeforeUnmount,onMounted,ref,watch} = await importShared('vue');
const AUTOPLAY_INTERVAL = 8e3;
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "Dashboard",
  props: {
    config: { default: () => ({}) },
    allowRefresh: { type: Boolean, default: true },
    api: { default: () => ({}) },
    hostSdk: { default: null },
    pluginId: { default: "Cirvel" },
    sourcePluginId: { default: "" },
    nativeSubscribe: { type: [Function, null], default: null }
  },
  setup(__props) {
    const props = __props;
    const bridge = useHostBridge(props);
    const {
      snapshot,
      decisionItems,
      activeDecisionCount,
      isLoading,
      isError,
      errorMessage,
      refreshing,
      refresh,
      silentPoll
    } = useCirvelStatus(bridge.getApi, bridge.getPluginId, bridge.getToast);
    let refreshTimer;
    const stopRefreshTimer = () => {
      if (refreshTimer) {
        clearInterval(refreshTimer);
        refreshTimer = void 0;
      }
    };
    watch(
      [() => props.allowRefresh, () => props.config?.attrs?.refresh],
      ([allowed, seconds]) => {
        stopRefreshTimer();
        const sec = typeof seconds === "number" && Number.isFinite(seconds) ? seconds : 0;
        if (allowed && sec > 0) refreshTimer = setInterval(() => void silentPoll(), sec * 1e3);
      },
      { immediate: true }
    );
    const vm = computed(
      () => buildDashboardViewModel(snapshot.value, decisionItems.value, activeDecisionCount.value, isError.value)
    );
    const canNavigate = computed(() => snapshot.value.sidebarNavEnabled && !isLoading.value && !isError.value);
    function openMainPage() {
      if (canNavigate.value) void bridge.openAppPage("main");
    }
    const activeIndex = ref(0);
    const isHovered = ref(false);
    const isFocusWithin = ref(false);
    const touchStartX = ref(null);
    const failedBackdrop = ref({});
    const exhaustedCollages = ref({});
    let pointerActivating = false;
    let autoplayTimer;
    const slides = computed(() => vm.value.slides);
    watch(
      () => slides.value.length,
      (len) => {
        if (activeIndex.value >= len) activeIndex.value = 0;
      }
    );
    const activeSlide = computed(() => slides.value[activeIndex.value] ?? null);
    function hasSlideCollage(slide) {
      return Boolean(
        slide.collagePosters?.length && !exhaustedCollages.value[buildCollageKey(slide.id, slide.collagePosters)]
      );
    }
    function markCollageExhausted(slide) {
      const key = buildCollageKey(slide.id, slide.collagePosters);
      if (!exhaustedCollages.value[key]) exhaustedCollages.value = { ...exhaustedCollages.value, [key]: true };
    }
    function resolveSlideSrc(slide) {
      const st = failedBackdrop.value[slide.id];
      if (st === "broken") return void 0;
      return st === "fallback" ? slide.backdropFallbackUrl : slide.backdropUrl || slide.backdropFallbackUrl;
    }
    function onBackdropError(slide) {
      const cur = failedBackdrop.value[slide.id];
      failedBackdrop.value = {
        ...failedBackdrop.value,
        [slide.id]: !cur && slide.backdropFallbackUrl && slide.backdropFallbackUrl !== slide.backdropUrl ? "fallback" : "broken"
      };
    }
    const alwaysShowStatusPill = computed(
      () => !snapshot.value.connection.connected || !snapshot.value.enabled || isError.value || activeDecisionCount.value > 0 || slides.value.length === 0
    );
    const topStatusText = computed(() => {
      if (isError.value || !snapshot.value.enabled || !snapshot.value.connection.connected) return vm.value.badge.label;
      if (activeDecisionCount.value > 0) return vm.value.badge.label;
      return activeSlide.value ? vm.value.serverLabel : "已连接";
    });
    const standbyHeadline = computed(() => {
      if (vm.value.primaryNotice) return vm.value.primaryNotice.text;
      if (snapshot.value.stats.totalFreedBytes > 0) {
        return `累计已腾出 ${formatBytes(snapshot.value.stats.totalFreedBytes)}`;
      }
      return "Cirvel 联动已就绪";
    });
    const standbyMeta = computed(() => {
      const parts = [vm.value.serverLabel];
      if (vm.value.lastContactText) parts.push(vm.value.lastContactText);
      return parts.filter(Boolean).join(" · ");
    });
    function showPrev() {
      if (slides.value.length < 2) return;
      activeIndex.value = (activeIndex.value - 1 + slides.value.length) % slides.value.length;
    }
    function showNext() {
      if (slides.value.length < 2) return;
      activeIndex.value = (activeIndex.value + 1) % slides.value.length;
    }
    function handlePointerDown() {
      pointerActivating = true;
      isFocusWithin.value = false;
    }
    function handlePointerRelease() {
      pointerActivating = false;
    }
    function handleKeyDown() {
      pointerActivating = false;
    }
    function releaseControlPointerFocus(ev) {
      if (pointerActivating || ev.detail > 0) {
        pointerActivating = false;
        isFocusWithin.value = false;
        ev.currentTarget?.blur?.();
      }
    }
    function handlePrevClick(ev) {
      releaseControlPointerFocus(ev);
      showPrev();
    }
    function handleNextClick(ev) {
      releaseControlPointerFocus(ev);
      showNext();
    }
    function handleSelectSlide(idx, ev) {
      releaseControlPointerFocus(ev);
      activeIndex.value = idx;
    }
    function handleTouchStart(ev) {
      pointerActivating = true;
      isFocusWithin.value = false;
      touchStartX.value = ev.changedTouches[0]?.clientX ?? null;
    }
    function handleTouchEnd(ev) {
      pointerActivating = false;
      if (touchStartX.value === null) return;
      const dx = (ev.changedTouches[0]?.clientX ?? touchStartX.value) - touchStartX.value;
      touchStartX.value = null;
      if (Math.abs(dx) < 48) return;
      if (dx > 0) showPrev();
      else showNext();
    }
    function handleTouchCancel() {
      pointerActivating = false;
      touchStartX.value = null;
    }
    function matchesFocusVisible(el) {
      if (!el || typeof el.matches !== "function") return false;
      try {
        return el.matches(":focus-visible");
      } catch {
        return false;
      }
    }
    function hasFocusVisibleInCard(card) {
      if (!card) return false;
      if (matchesFocusVisible(card)) return true;
      if (typeof card.querySelector !== "function") return false;
      try {
        return Boolean(card.querySelector(":focus-visible"));
      } catch {
        return false;
      }
    }
    function handleFocusIn(ev) {
      if (!pointerActivating && matchesFocusVisible(ev.target)) {
        isFocusWithin.value = true;
      }
      pointerActivating = false;
    }
    function handleMouseLeave(ev) {
      isHovered.value = false;
      if (!hasFocusVisibleInCard(ev.currentTarget)) isFocusWithin.value = false;
    }
    function handleFocusOut(ev) {
      const card = ev.currentTarget;
      const next = ev.relatedTarget;
      if (card && next && card.contains(next)) return;
      isFocusWithin.value = false;
    }
    function clearAmbientHover() {
      isHovered.value = false;
    }
    function handleVisibilityChange() {
      if (typeof document !== "undefined" && document.hidden) {
        isHovered.value = false;
      }
    }
    function stopAutoplay() {
      if (autoplayTimer) {
        clearInterval(autoplayTimer);
        autoplayTimer = void 0;
      }
    }
    function startAutoplay() {
      stopAutoplay();
      if (typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
      if (slides.value.length < 2) return;
      autoplayTimer = setInterval(() => {
        if (!isHovered.value && !isFocusWithin.value) showNext();
      }, AUTOPLAY_INTERVAL);
    }
    watch(
      () => [slides.value.length, activeIndex.value],
      () => startAutoplay()
    );
    onMounted(() => {
      startAutoplay();
      if (typeof document !== "undefined") {
        document.documentElement?.addEventListener("mouseleave", clearAmbientHover);
        document.documentElement?.addEventListener("pointerleave", clearAmbientHover);
        document.addEventListener("visibilitychange", handleVisibilityChange);
      }
      if (typeof window !== "undefined") {
        window.addEventListener("blur", clearAmbientHover);
      }
    });
    onBeforeUnmount(() => {
      stopRefreshTimer();
      stopAutoplay();
      if (typeof document !== "undefined") {
        document.documentElement?.removeEventListener("mouseleave", clearAmbientHover);
        document.documentElement?.removeEventListener("pointerleave", clearAmbientHover);
        document.removeEventListener("visibilitychange", handleVisibilityChange);
      }
      if (typeof window !== "undefined") {
        window.removeEventListener("blur", clearAmbientHover);
      }
    });
    return (_ctx, _cache) => {
      const _component_VSkeletonLoader = _resolveComponent("VSkeletonLoader");
      const _component_VWindowItem = _resolveComponent("VWindowItem");
      const _component_VWindow = _resolveComponent("VWindow");
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VCard = _resolveComponent("VCard");
      return _openBlock(), _createBlock(_component_VCard, {
        "data-glass-optical-mode": !_unref(isLoading) ? "excluded" : void 0,
        class: _normalizeClass(["cv-dashboard-card dashboard-grid-adaptive-size dashboard-grid-fill dashboard-grid-no-drag", {
          "cv-dashboard-card--clickable": canNavigate.value
        }]),
        role: canNavigate.value ? "link" : void 0,
        tabindex: canNavigate.value ? "0" : void 0,
        "aria-label": canNavigate.value ? "打开 Cirvel 状态页" : void 0,
        onPointerdown: handlePointerDown,
        onPointerup: handlePointerRelease,
        onPointercancel: handlePointerRelease,
        onMousedown: handlePointerDown,
        onMouseup: handlePointerRelease,
        onMouseenter: _cache[3] || (_cache[3] = ($event) => isHovered.value = true),
        onMouseleave: handleMouseLeave,
        onPointerleave: handleMouseLeave,
        onFocusin: handleFocusIn,
        onFocusout: handleFocusOut,
        onTouchstartPassive: handleTouchStart,
        onTouchendPassive: handleTouchEnd,
        onTouchcancelPassive: handleTouchCancel,
        onClick: openMainPage,
        onKeydown: [
          handleKeyDown,
          _withKeys(_withModifiers(openMainPage, ["self", "prevent"]), ["enter"]),
          _withKeys(_withModifiers(openMainPage, ["self", "prevent"]), ["space"])
        ]
      }, {
        default: _withCtx(() => [
          _unref(isLoading) ? (_openBlock(), _createBlock(_component_VSkeletonLoader, {
            key: 0,
            type: "image",
            class: "cv-cinema-skeleton"
          })) : (_openBlock(), _createElementBlock(_Fragment, { key: 1 }, [
            slides.value.length > 0 ? (_openBlock(), _createBlock(_component_VWindow, {
              key: 0,
              modelValue: activeIndex.value,
              "onUpdate:modelValue": _cache[0] || (_cache[0] = ($event) => activeIndex.value = $event),
              class: "cv-cinema-window",
              touch: false
            }, {
              default: _withCtx(() => [
                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(slides.value, (slide) => {
                  return _openBlock(), _createBlock(_component_VWindowItem, {
                    key: slide.id,
                    class: "cv-cinema-slide"
                  }, {
                    default: _withCtx(() => [
                      _createElementVNode("div", _hoisted_1, [
                        hasSlideCollage(slide) ? (_openBlock(), _createBlock(PosterCollage, {
                          key: 0,
                          posters: slide.collagePosters,
                          onExhausted: ($event) => markCollageExhausted(slide)
                        }, null, 8, ["posters", "onExhausted"])) : (_openBlock(), _createElementBlock("img", {
                          key: 1,
                          src: resolveSlideSrc(slide) || _unref(fallbackStageStillUrl),
                          alt: "",
                          class: _normalizeClass(["cv-cinema-image", { "cv-cinema-image--fallback": !resolveSlideSrc(slide) }]),
                          onError: ($event) => resolveSlideSrc(slide) && onBackdropError(slide)
                        }, null, 42, _hoisted_2))
                      ])
                    ]),
                    _: 2
                  }, 1024);
                }), 128))
              ]),
              _: 1
            }, 8, ["modelValue"])) : (_openBlock(), _createElementBlock("div", _hoisted_3, [
              _createElementVNode("img", {
                src: _unref(fallbackStageStillUrl),
                alt: "",
                class: "cv-cinema-image cv-cinema-image--fallback"
              }, null, 8, _hoisted_4)
            ])),
            _cache[9] || (_cache[9] = _createElementVNode("div", {
              class: "cv-cinema-shade",
              "aria-hidden": "true"
            }, null, -1)),
            _createElementVNode("header", _hoisted_5, [
              _createElementVNode("div", _hoisted_6, [
                _createVNode(CirvelMark, { size: 20 }),
                _createVNode(CirvelWordmark, {
                  height: 11,
                  tone: "light"
                })
              ]),
              _createElementVNode("div", {
                class: _normalizeClass(["cv-cinema-pill cv-cinema-pill--status cv-num", [`cv-cinema-pill--${vm.value.badge.tone}`, { "cv-cinema-pill--pinned": alwaysShowStatusPill.value }]])
              }, [
                _createElementVNode("span", {
                  class: _normalizeClass(["cv-cinema-dot", `cv-cinema-dot--${vm.value.badge.tone}`]),
                  "aria-hidden": "true"
                }, null, 2),
                _createElementVNode("span", _hoisted_7, _toDisplayString(topStatusText.value), 1)
              ], 2)
            ]),
            _unref(isError) ? (_openBlock(), _createElementBlock("div", _hoisted_8, [
              _cache[5] || (_cache[5] = _createElementVNode("h2", { class: "cv-cinema-title" }, "暂时无法读取插件状态", -1)),
              _createElementVNode("p", _hoisted_9, _toDisplayString(_unref(ensureSentencePeriod)(_unref(errorMessage) || "插件服务可能正在重启，或者网络连接暂时中断")), 1),
              props.allowRefresh ? (_openBlock(), _createElementBlock("button", {
                key: 0,
                type: "button",
                class: "cv-cinema-retry-btn mt-3",
                disabled: _unref(refreshing),
                onClick: _cache[1] || (_cache[1] = _withModifiers(
                  //@ts-ignore
                  (...args) => _unref(refresh) && _unref(refresh)(...args),
                  ["stop"]
                ))
              }, [
                _createVNode(_component_VIcon, {
                  icon: "mdi-refresh",
                  size: "15"
                }),
                _cache[4] || (_cache[4] = _createElementVNode("span", null, "重试", -1))
              ], 8, _hoisted_10)) : _createCommentVNode("", true)
            ])) : !_unref(snapshot).enabled ? (_openBlock(), _createElementBlock("div", _hoisted_11, [..._cache[6] || (_cache[6] = [
              _createElementVNode("h2", { class: "cv-cinema-title" }, "Cirvel 插件已停用", -1),
              _createElementVNode("p", { class: "cv-cinema-overview" }, "启用后自动恢复 Plex 入库同步、删片联动清理与消息通知。", -1)
            ])])) : !_unref(snapshot).connection.connected ? (_openBlock(), _createElementBlock("div", _hoisted_12, [
              _cache[7] || (_cache[7] = _createElementVNode("h2", { class: "cv-cinema-title" }, "连上 Cirvel 开启双向联动", -1)),
              _createElementVNode("div", _hoisted_13, _toDisplayString(vm.value.disconnectedHint), 1),
              _cache[8] || (_cache[8] = _createElementVNode("p", { class: "cv-cinema-overview" }, " 将插件密钥填入 Cirvel 面板的「MoviePilot」页，整理入库、订阅进度与删片清理就会自动同步。 ", -1))
            ])) : activeSlide.value ? (_openBlock(), _createElementBlock("div", _hoisted_14, [
              _createElementVNode("h2", _hoisted_15, _toDisplayString(activeSlide.value.title), 1),
              activeSlide.value.meta ? (_openBlock(), _createElementBlock("div", _hoisted_16, _toDisplayString(activeSlide.value.meta), 1)) : _createCommentVNode("", true),
              _createElementVNode("p", _hoisted_17, _toDisplayString(activeSlide.value.overview), 1)
            ])) : (_openBlock(), _createElementBlock("div", _hoisted_18, [
              _createElementVNode("h2", _hoisted_19, _toDisplayString(standbyHeadline.value), 1),
              standbyMeta.value ? (_openBlock(), _createElementBlock("div", _hoisted_20, _toDisplayString(standbyMeta.value), 1)) : _createCommentVNode("", true),
              _createElementVNode("p", _hoisted_21, _toDisplayString(vm.value.standbyNote), 1)
            ])),
            slides.value.length > 1 ? (_openBlock(), _createElementBlock(_Fragment, { key: 7 }, [
              _createElementVNode("button", {
                type: "button",
                class: "cv-cinema-arrow cv-cinema-arrow--prev",
                "aria-label": "上一部入库影片",
                onClick: _withModifiers(handlePrevClick, ["stop"])
              }, [
                _createVNode(_component_VIcon, {
                  icon: "mdi-chevron-left",
                  size: "22"
                })
              ]),
              _createElementVNode("div", {
                class: "cv-cinema-pagination",
                role: "tablist",
                "aria-label": "切换最近入库影片",
                onClick: _cache[2] || (_cache[2] = _withModifiers(() => {
                }, ["stop"]))
              }, [
                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(slides.value, (slide, idx) => {
                  return _openBlock(), _createElementBlock("button", {
                    key: slide.id,
                    type: "button",
                    class: _normalizeClass(["cv-cinema-page", { "is-active": activeIndex.value === idx }]),
                    "aria-label": `第 ${idx + 1} 部入库影片 ${slide.title}`,
                    "aria-current": activeIndex.value === idx ? "true" : void 0,
                    onClick: _withModifiers(($event) => handleSelectSlide(idx, $event), ["stop"])
                  }, null, 10, _hoisted_22);
                }), 128))
              ]),
              _createElementVNode("button", {
                type: "button",
                class: "cv-cinema-arrow cv-cinema-arrow--next",
                "aria-label": "下一部入库影片",
                onClick: _withModifiers(handleNextClick, ["stop"])
              }, [
                _createVNode(_component_VIcon, {
                  icon: "mdi-chevron-right",
                  size: "22"
                })
              ])
            ], 64)) : _createCommentVNode("", true)
          ], 64))
        ]),
        _: 1
      }, 8, ["data-glass-optical-mode", "class", "role", "tabindex", "aria-label", "onKeydown"]);
    };
  }
});

const Dashboard = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-dda708f6"]]);

export { Dashboard as default };
