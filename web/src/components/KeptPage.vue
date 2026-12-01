<script setup lang="ts">
import {
  onMounted,
  onUnmounted,
  provide,
  shallowReactive,
  toRef,
  watch,
} from "vue";
import { routeLocationKey, useRoute, useRouter } from "vue-router";
import { pageShownKey } from "../shown";

// A top-bar page, which stays in the document while another page is shown, so coming back to it is
// instant. It is hidden with content-visibility, which keeps the browser's layout of it: a page taken
// out of the document (display: none, or Vue's KeepAlive) is laid out again when it returns, and for
// the thousands of rows of Skills that alone takes about a second.
//
// A page kept this way must not do three things, and this sees to them for the page and everything
// in it:
// - Follow the address bar. useRoute() is the address of whichever page is shown, so a hidden Jobs
//   page would re-draw every tile for the Skills page's address. The page gets a route of its own,
//   which changes only while the address is this page's.
// - Work while hidden. The page is told when it is shown (shown.ts), to stop its polling meanwhile
//   and to ask for fresh data when it is back.
// - Lose its place. The window's scroll position is put back when the page is shown again.
const props = defineProps<{ shown: boolean }>();
provide(pageShownKey, toRef(props, "shown"));

const address = useRoute();
const path = address.path;
const own = shallowReactive({ ...address });
watch(
  () => address.fullPath,
  () => {
    if (address.path === path && address.fullPath !== own.fullPath)
      Object.assign(own, address);
  },
  { flush: "sync" }, // before anything in the page reads the route for this change
);
provide(routeLocationKey, own);

let scrolledTo = 0;
const stopNoting = useRouter().beforeEach((_to, from) => {
  if (from.path === path) scrolledTo = window.scrollY;
});
const scrollBack = () => window.scrollTo(0, scrolledTo);
onMounted(scrollBack);
watch(
  () => props.shown,
  (shown) => {
    if (shown) scrollBack();
  },
  { flush: "post" }, // once the page is back on screen
);
onUnmounted(stopNoting);
</script>

<template>
  <div class="kept-page" :class="{ hidden: !shown }">
    <slot />
  </div>
</template>
