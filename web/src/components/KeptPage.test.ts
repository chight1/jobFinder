import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, test, vi } from "vitest";
import { defineComponent, h } from "vue";
import { createMemoryHistory, createRouter, useRoute } from "vue-router";
import KeptPage from "./KeptPage.vue";

let listSetups = 0;
const listSaw: string[] = []; // every address the list page drew

const List = defineComponent({
  setup() {
    listSetups++;
    const route = useRoute();
    return () => {
      listSaw.push(route.fullPath);
      return h("p", `list ${route.fullPath}`);
    };
  },
});

/** The list page kept as App.vue keeps a top-bar page: shown while the address is its own. */
async function app(start: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/list", component: List, meta: { title: "List" } },
      { path: "/other", component: List, meta: { title: "Other" } },
    ],
  });
  await router.push(start);
  const Pages = defineComponent({
    setup() {
      const route = useRoute();
      return () =>
        h(KeptPage, { shown: route.path === "/list" }, () => h(List));
    },
  });
  const wrapper = mount(Pages, { global: { plugins: [router] } });
  await flushPromises();
  return { router, wrapper };
}

const scrollTo = vi.fn();
function scrollWindowTo(y: number) {
  Object.defineProperty(window, "scrollY", { value: y, configurable: true });
}

beforeEach(() => {
  listSetups = 0;
  listSaw.length = 0;
  window.scrollTo = scrollTo;
  scrollTo.mockClear();
  scrollWindowTo(0);
});

test("a page left and come back to is the same page, not a new one", async () => {
  const { router, wrapper } = await app("/list?status=applied");
  await router.push("/other");
  expect(wrapper.get(".kept-page").classes()).toContain("hidden");

  await router.push("/list?status=applied");
  expect(wrapper.get(".kept-page").classes()).not.toContain("hidden");
  expect(wrapper.text()).toBe("list /list?status=applied");
  expect(listSetups).toBe(1);
});

test("a hidden page does not see the other page's address", async () => {
  const { router } = await app("/list?status=applied");
  await router.push("/other?q=acme");

  expect(listSaw).toEqual(["/list?status=applied"]);
});

test("a page follows its own address while shown", async () => {
  const { router, wrapper } = await app("/list");
  await router.push("/list?status=applied");

  expect(wrapper.text()).toBe("list /list?status=applied");
});

test("the scroll position comes back with the page", async () => {
  const { router } = await app("/list");
  expect(scrollTo).toHaveBeenLastCalledWith(0, 0); // a page starts at its top

  scrollWindowTo(1200);
  await router.push("/other");
  scrollWindowTo(0);
  await router.push("/list");
  expect(scrollTo).toHaveBeenLastCalledWith(0, 1200);
});
