import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, test, vi } from "vitest";
import { createMemoryHistory, createRouter } from "vue-router";
import { api, type SkillsPage } from "../api/client";
import SkillsView from "./SkillsView.vue";

vi.mock("../api/client", () => ({ api: { GET: vi.fn(), POST: vi.fn() } }));
const get = vi.mocked(api.GET);
type Reply = Awaited<ReturnType<typeof api.GET>>;

const PAGE: SkillsPage = {
  skills: [
    {
      key: "go",
      name: "Go",
      jobs: 2,
      share: 0.5,
      main: 1,
      level: 0,
      avg_score: 70,
    },
  ],
  job_count: 4,
  unseen: [],
  levels: [0, 1, 2, 3],
  filters: [
    {
      key: "rating",
      label: "Rating",
      look: "dots",
      options: [
        { key: "green", label: "Green", on: true },
        { key: "red", label: "Red", on: false },
      ],
    },
  ],
};

/** The Skills page at an address, with the API answering PAGE. */
async function skillsPage(address: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/skills", component: SkillsView, meta: { title: "Skills" } },
      { path: "/jobs", component: SkillsView, meta: { title: "Jobs" } },
    ],
  });
  await router.push(address);
  const wrapper = mount(SkillsView, { global: { plugins: [router] } });
  await flushPromises();
  return { router, wrapper };
}

beforeEach(() => {
  localStorage.clear();
  get.mockReset();
  get.mockResolvedValue({ data: PAGE } as Reply);
});

test("the skills are counted under the filters in the address", async () => {
  await skillsPage("/skills?rating=green");

  expect(get).toHaveBeenLastCalledWith("/skills", {
    params: { query: { rating: "green" } },
  });
});

test("a filter dot flips its option in the address, and the count is asked for again", async () => {
  const { router, wrapper } = await skillsPage("/skills?rating=green");
  await wrapper.get("button.dot.red").trigger("click");
  await flushPromises();

  expect(router.currentRoute.value.query).toEqual({ rating: ["green", "red"] });
  expect(get).toHaveBeenLastCalledWith("/skills", {
    params: { query: { rating: ["green", "red"] } },
  });
});

test("a skill links to the jobs table under the same filters", async () => {
  const { wrapper } = await skillsPage("/skills?rating=green");

  expect(wrapper.get("tbody a").attributes("href")).toBe(
    "/jobs?rating=green&skill=go",
  );
});

test("the last filters are remembered for the next visit", async () => {
  await skillsPage("/skills?rating=green");

  expect(JSON.parse(localStorage.getItem("skills.query")!)).toEqual({
    rating: "green",
  });
});
