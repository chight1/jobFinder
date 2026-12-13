import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, test, vi } from "vitest";
import { api, type BlacklistEntry } from "../api/client";
import BlacklistView from "./BlacklistView.vue";

vi.mock("../api/client", () => ({ api: { GET: vi.fn(), POST: vi.fn() } }));
const get = vi.mocked(api.GET);
const post = vi.mocked(api.POST);
type Reply = Awaited<ReturnType<typeof api.GET>>;
type Posted = Awaited<ReturnType<typeof api.POST>>;

const ACME: BlacklistEntry = {
  company_norm: "acme",
  company: "Acme",
  added_at: "2026-12-01T00:00:00+00:00",
  hidden: 3,
  boards: [
    { ats: "greenhouse", slug: "acme", blocked: true },
    {
      ats: "workday",
      slug: "group.wd1.myworkdayjobs.com/Careers",
      blocked: false,
    },
  ],
};

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  get.mockResolvedValue({ data: [ACME] } as Reply);
});

test("each company board says whether it is still collected", async () => {
  const wrapper = mount(BlacklistView);
  await flushPromises();

  const chips = wrapper.findAll(".chip.board").map((chip) => chip.text());
  expect(chips).toEqual([
    "greenhouse: acme · not collected",
    "workday: group.wd1.myworkdayjobs.com/Careers · still collected",
  ]);
  expect(wrapper.findAll(".chip.board.blocked")).toHaveLength(1);
  expect(wrapper.findAll(".chip.board.collected")).toHaveLength(1);
});

test("removing an employer is asked for by its key, and the list is read again", async () => {
  post.mockResolvedValue({
    data: { restored: 3, boards_unblocked: 1 },
  } as Posted);
  const wrapper = mount(BlacklistView);
  await flushPromises();
  await wrapper.get("tbody button").trigger("click");
  await flushPromises();

  expect(post).toHaveBeenCalledWith("/blacklist/remove", {
    body: { company_norm: "acme" },
  });
  expect(get).toHaveBeenCalledTimes(2);
});
