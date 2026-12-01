<script setup lang="ts">
import { nextTick, shallowRef, watch, type Component } from "vue";
import { RouterLink, RouterView, useRoute } from "vue-router";
import { announcement } from "./announce";
import KeptPage from "./components/KeptPage.vue";

// The top bar. Every job is on Jobs; its filters stand in for separate lists.
const tabs: { name: string; to: string }[] = [
  { name: "Jobs", to: "/jobs" },
  { name: "Skills", to: "/skills" },
  { name: "Health", to: "/health" },
  { name: "Blacklist", to: "/blacklist" },
  { name: "Activity", to: "/activity" },
  { name: "Data", to: "/data" },
];

const route = useRoute();

// The top-bar pages opened so far. Each stays in the document once opened, hidden while another page
// is shown, so going back to one is instant and it is where you left it; KeptPage says what that takes.
const opened = shallowRef<{ path: string; component: Component }[]>([]);
watch(
  () => route.path,
  (path) => {
    const component = route.matched.at(-1)?.components?.default;
    const isOpen = opened.value.some((page) => page.path === path);
    if (route.meta.kept && component && !isOpen)
      opened.value = [...opened.value, { path, component }];
  },
  { immediate: true },
);

// Moving to another page changes nothing a screen reader notices, so focus goes to the new page's
// heading, which it then reads. Not on the first load: the browser handles that.
watch(
  () => route.path,
  async () => {
    await nextTick();
    const page =
      document.querySelector<HTMLElement>("main > .kept-page:not(.hidden)") ??
      document.querySelector<HTMLElement>("main");
    const target = page?.querySelector<HTMLElement>("h1") ?? page;
    target?.setAttribute("tabindex", "-1");
    target?.focus({ preventScroll: true });
  },
);
</script>

<template>
  <nav class="topbar" aria-label="Pages">
    <RouterLink v-for="tab in tabs" :key="tab.name" :to="tab.to">
      {{ tab.name }}
    </RouterLink>
  </nav>
  <main>
    <!-- A job's or packet's page starts fresh each time: keyed by path, so a query change keeps it.
         It comes first, so its heading is the first in main. -->
    <RouterView v-if="!route.meta.kept" :key="route.path" />
    <KeptPage
      v-for="page in opened"
      :key="page.path"
      :shown="page.path === route.path"
    >
      <component :is="page.component" />
    </KeptPage>
  </main>
  <div class="sr-only" aria-live="polite">{{ announcement }}</div>
</template>
