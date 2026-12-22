<script setup lang="ts">
/**
 * Global chrome (SCREENS / prototype fidelity): the slate sidebar (extracted to
 * components/chrome/SideNav.vue, issue 384) and the 57px slate top bar (cluster switcher and
 * global time picker · the search in the middle · bell and avatar, issue 1347), plus the health/freshness/history
 * banners and the routed content column. Owns the global range ⇄ URL sync and the
 * health-polling lifecycle.
 */
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { RouterView, useRoute, useRouter } from 'vue-router'

import ClusterSwitcher from '@/components/chrome/ClusterSwitcher.vue'
import CommandPalette from '@/components/chrome/CommandPalette.vue'
import NotificationBell from '@/components/chrome/NotificationBell.vue'
import SideNav from '@/components/chrome/SideNav.vue'
import UserMenu from '@/components/chrome/UserMenu.vue'
import AppIcon from '@/components/ui/AppIcon.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import UiButton from '@/components/ui/UiButton.vue'
import CrashBoundary from '@/components/system/CrashBoundary.vue'
import BackendHealthBanner from '@/components/system/BackendHealthBanner.vue'
import RetirementCountdownBanner from '@/components/system/RetirementCountdownBanner.vue'
import ScannerFreshnessBanner from '@/components/system/ScannerFreshnessBanner.vue'
import GlobalTimePicker from '@/components/time-travel/GlobalTimePicker.vue'
import ToastStack from '@/components/ui/ToastStack.vue'
import UiLoadingBar from '@/components/ui/UiLoadingBar.vue'
import { useGlobalUrlStamp } from '@/composables/useGlobalUrlStamp'
import { preloadPages } from '@/router/preload'
import { useAuthStore } from '@/stores/auth'
import { useClusterStore } from '@/stores/cluster'
import { useHealthStore } from '@/stores/health'
import { useTimeTravelStore } from '@/stores/timeTravel'
import { isColdStart } from '@/system/coldStart'
import { lastDataAt } from '@/system/freshness'
import { pendingWork } from '@/system/pendingWork'
import { clusterFromQuery, nowWindowLabel, ttFromQuery } from '@/system/globalUrl'

const auth = useAuthStore()
const clusterStore = useClusterStore()
const health = useHealthStore()
const timeTravel = useTimeTravelStore()
const route = useRoute()
const router = useRouter()

/* ---- the global range ⇄ URL (restorable-state rule, audit 343) ---- */
// restore BEFORE child views mount, so their first reads already carry the range
const fromUrl = ttFromQuery(route.query)
if (fromUrl) {
  if (fromUrl.t !== null) {
    timeTravel.rewindTo(fromUrl.t)
    timeTravel.setWindow(fromUrl.win, `→ ${lastDataAt(fromUrl.t)}`)
  } else {
    timeTravel.setWindow(fromUrl.win, nowWindowLabel(fromUrl.win))
  }
}
// deep link's tenant (issue 433) — resolved against the registry once fetchClusters lands
const urlCluster = clusterFromQuery(route.query)

useGlobalUrlStamp()

/** Zero-clusters cold start (M9f) — which sections stay live lives in `isColdStart`. */
const coldStart = computed(() =>
  isColdStart({ none: clusterStore.none, section: route.meta.section as string | undefined }),
)

/** A page change or an API request is open: the top bar's loading bar (issue 902). */
const busy = computed(() => pendingWork.value > 0)

/** Section identity echo (§8.5 specimen): the route's sidebar-group accent, exposed as a CSS
 * var the head-card's top bar reads — wayfinding chroma only. */
const sectAccent = computed(() => {
  const sect = route.meta.section as string | undefined
  return sect ? { '--sect-accent': `var(--sect-${sect})` } : {}
})

/* ---- ⌘K command palette (M9f slice 2) ---- */
const paletteOpen = ref(false)
const metaKeyLabel = /mac/i.test(navigator.platform) ? '⌘' : 'ctrl+'
function onGlobalKey(e: KeyboardEvent) {
  if (e.key.toLowerCase() === 'k' && (e.metaKey || e.ctrlKey)) {
    e.preventDefault()
    paletteOpen.value = !paletteOpen.value
  }
}

onMounted(() => {
  health.startPolling()
  void clusterStore.fetchClusters(urlCluster)
  document.addEventListener('keydown', onGlobalKey)
  preloadPages(router)
})
onUnmounted(() => {
  health.stopPolling()
  document.removeEventListener('keydown', onGlobalKey)
})
</script>

<template>
  <div class="shell">
    <SideNav />

    <div class="main">
      <header class="topbar">
        <div class="topbar-left">
          <ClusterSwitcher />
          <GlobalTimePicker />
        </div>
        <div class="topbar-mid">
          <button type="button" class="global-search bar-control press" aria-label="Global search" @click="paletteOpen = true">
            <AppIcon name="search" :size="14" />
            <span class="gs-hint">Search vuln, image, namespace…</span>
            <kbd>{{ metaKeyLabel }}K</kbd>
          </button>
        </div>
        <div class="topbar-right">
          <NotificationBell />
          <UserMenu />
        </div>
        <UiLoadingBar :busy="busy" />
      </header>

      <BackendHealthBanner />
      <ScannerFreshnessBanner />
      <RetirementCountdownBanner />
      <p v-if="clusterStore.failed && clusterStore.clusters.length === 0" class="load-error" role="alert">
        JAVV cannot show the cluster list. Each screen needs it. Check the backend connection, then reload the page.
      </p>
      <Transition name="t-fade">
        <div v-if="!timeTravel.isNow" class="sys-line tone-hist" role="status">
          <AppIcon class="sys-icon" name="rewind" :size="15" />
          History: the data as the scanners saw it at
          <span class="mono">{{ new Date(timeTravel.t as string).toLocaleString(undefined, { hour12: false }) }}</span>
          <button class="back-to-now press" @click="timeTravel.backToNow()">Back to now</button>
        </div>
      </Transition>

      <main class="content page-motion" :class="{ 'content-wide': $route.meta.wide }" :style="sectAccent" :aria-busy="busy || undefined">
        <EmptyState
          v-if="coldStart"
          page-title
          icon="layers"
          title="No clusters yet"
          hint="Create a scanner token, then deploy the scanners. JAVV shows the data when the first scan arrives."
        >
          <UiButton
            v-if="auth.hasCapability('can_manage_tokens')"
            variant="primary"
            @click="router.push('/settings/tokens')"
          >
            Create a scanner token
          </UiButton>
        </EmptyState>
        <CrashBoundary v-else>
          <RouterView />
        </CrashBoundary>
      </main>
    </div>

    <ToastStack />
    <CommandPalette v-if="paletteOpen" @close="paletteOpen = false" />
  </div>
</template>

<style scoped>
.shell {
  /* desktop-first ops dashboard: 1024px design floor (audit ruling) — below it the app
     scrolls as ONE intact piece; a true responsive pass is an M9f decision, not an accident */
  min-width: 1024px;
  display: flex;
  min-height: 100vh;
}

/* ---- topbar (prototype .topbar family) ---- */
.main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
}
/* the slate bar (issue 1347, operator rulings 2026-12-09 and 2026-12-10 on the live page): no
   page name, the cluster and the time at the left, the search in the middle, the bell and the
   avatar at the right. It is 57px with its line, as the sidebar head, so the two lines sit on one
   pixel row and a 40px control starts on a whole pixel (y = 8) */
.topbar {
  position: relative;
  height: 57px;
  flex: none;
  background: var(--slate);
  border-bottom: 1px solid var(--side-foot-line);
  /* the middle column holds the search at 320px at most, so it sits at the center when the side
     groups leave room, and moves right of the center at narrower widths */
  display: grid;
  grid-template-columns: minmax(min-content, 1fr) minmax(180px, 320px) minmax(min-content, 1fr);
  align-items: center;
  gap: 14px;
  padding: 0 22px;
}
.topbar-left {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}
.topbar-mid {
  display: flex;
  justify-content: center;
  min-width: 0;
}
.topbar-right {
  display: flex;
  justify-self: end;
  min-width: 0;
  align-items: center;
  gap: 14px;
}
/* the look is the .bar-control skin of base.css; at the 1024 floor the hint truncates first */
.global-search {
  display: flex;
  flex: 1 1 auto;
  align-items: center;
  gap: 8px;
  min-width: 0;
  padding: 0 12px;
  font-family: var(--font-ui);
}
.gs-hint {
  flex: 1;
  text-align: left;
  font-size: var(--text-control);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.global-search kbd {
  font-family: var(--font-mono);
  font-size: var(--text-facet-label);
  background: transparent;
  border: 1px solid var(--table-head-line);
  border-radius: var(--r-chip);
  padding: 1px 5px;
  color: var(--side-fg);
  transition: color var(--dur-quick) var(--ease-out);
}
/* AA on the hover fill (operator ruling Q1 B, 2026-12-10): --side-fg is 4.19:1 there */
.global-search:hover kbd {
  color: var(--side-fg-hover);
}
@media (prefers-reduced-motion: reduce) {
  .global-search kbd {
    transition: none;
  }
}
.icon-btn {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--card);
  color: var(--soft);
  cursor: default;
}
.icon-btn:disabled {
  cursor: default;
  opacity: 0.6;
}

/* ---- banners + content ---- */
.back-to-now {
  margin-left: auto;
  border: 1px solid var(--hist-line);
  border-radius: var(--r-chip);
  background: var(--card);
  color: var(--hist-fg);
  font-size: var(--text-sm);
  padding: 3px 10px;
  cursor: default;
}
.content {
  flex: 1;
  max-width: var(--screen-max-w);
  width: 100%;
  margin: 0 auto;
  padding: var(--content-pad);
  padding-bottom: 72px;
}
/* data-dense screens (route meta `wide`) use the full viewport instead of the 1380px cap —
   an internal table scrollbar beside dead margin is worse than a wide table (operator ruling). */
.content-wide {
  max-width: none;
}
</style>
