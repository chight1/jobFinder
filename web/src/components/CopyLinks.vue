<script setup lang="ts">
import {
  computed,
  nextTick,
  onUnmounted,
  ref,
  useTemplateRef,
  watch,
} from "vue";
import { announce } from "../announce";

// The best postings' links, one per line, to paste somewhere in one go. A split button: the main part
// copies, the arrow picks how many (a preset, a typed number, or every job shown). This browser
// remembers the pick.
const props = defineProps<{ urls: string[] }>();
const PRESETS = [3, 5, 10] as const;
const SAVED_KEY = "jobs.copy";

type Choice = number | "all";
const choice = ref<Choice>(remembered());
const custom = ref<number | "">(
  typeof choice.value === "number" && !isPreset(choice.value)
    ? choice.value
    : "",
);
const open = ref(false);
const copied = ref(false);
const root = useTemplateRef("root");
const arrow = useTemplateRef("arrow");
const menu = useTemplateRef("menu");

function isPreset(count: number) {
  return (PRESETS as readonly number[]).includes(count);
}

// Storage can be blocked (a private window, say); the button then starts at 3.
function remembered(): Choice {
  try {
    const saved = JSON.parse(localStorage.getItem(SAVED_KEY) ?? "null");
    return saved === "all" || (Number.isInteger(saved) && saved > 0)
      ? saved
      : 3;
  } catch {
    return 3;
  }
}
watch(choice, (value) => {
  try {
    localStorage.setItem(SAVED_KEY, JSON.stringify(value));
  } catch {}
});

const label = computed(() => {
  if (copied.value) return "Copied";
  if (choice.value === "all") return "Copy all links";
  return choice.value === 1
    ? "Copy top link"
    : `Copy top ${choice.value} links`;
});

async function copyLinks() {
  const urls =
    choice.value === "all" ? props.urls : props.urls.slice(0, choice.value);
  try {
    await navigator.clipboard.writeText(urls.join("\n"));
    copied.value = true;
    announce(`Copied ${urls.length} ${urls.length === 1 ? "link" : "links"}`);
    setTimeout(() => (copied.value = false), 1500);
  } catch {
    announce("Could not copy the links");
  }
}

function pick(value: Choice) {
  choice.value = value;
  close();
}
function pickCustom() {
  if (Number.isInteger(custom.value) && (custom.value as number) > 0)
    pick(custom.value as number);
}

// The menu closes on a pick, on Escape (focus goes back to the arrow) and on a click anywhere else.
async function toggle() {
  open.value = !open.value;
  if (open.value) {
    await nextTick();
    menu.value
      ?.querySelector<HTMLElement>("[aria-checked='true'], .chosen")
      ?.focus();
  }
}
function close(refocus = false) {
  open.value = false;
  if (refocus) arrow.value?.focus();
}
function outside(event: PointerEvent) {
  if (open.value && !root.value?.contains(event.target as Node)) close();
}
document.addEventListener("pointerdown", outside);
onUnmounted(() => document.removeEventListener("pointerdown", outside));
</script>

<template>
  <div ref="root" class="split-button">
    <button type="button" :disabled="!urls.length" @click="copyLinks">
      {{ label }}
    </button>
    <button
      ref="arrow"
      type="button"
      class="split-arrow"
      aria-haspopup="menu"
      :aria-expanded="open"
      aria-label="How many links to copy"
      @click="toggle"
    >
      ▾
    </button>
    <div
      v-if="open"
      ref="menu"
      class="menu"
      role="menu"
      @keydown.esc="close(true)"
    >
      <button
        v-for="count in PRESETS"
        :key="count"
        type="button"
        role="menuitemradio"
        :aria-checked="choice === count"
        @click="pick(count)"
      >
        Top {{ count }}
      </button>
      <button
        type="button"
        role="menuitemradio"
        :aria-checked="choice === 'all'"
        @click="pick('all')"
      >
        All
      </button>
      <form class="menu-custom" @submit.prevent="pickCustom">
        <input
          v-model.number="custom"
          type="number"
          min="1"
          placeholder="Custom"
          aria-label="Custom number of links"
          :class="{ chosen: typeof choice === 'number' && !isPreset(choice) }"
        />
        <button type="submit">Set</button>
      </form>
    </div>
  </div>
</template>
