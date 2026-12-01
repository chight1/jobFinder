import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, test, vi } from "vitest";
import CopyLinks from "./CopyLinks.vue";

const URLS = [
  "https://a.test/1",
  "https://a.test/2",
  "https://a.test/3",
  "https://a.test/4",
  "https://a.test/5",
];
const writeText = vi.fn();
Object.defineProperty(navigator, "clipboard", {
  value: { writeText },
  configurable: true,
});

const button = () =>
  mount(CopyLinks, { props: { urls: URLS }, attachTo: document.body });

beforeEach(() => {
  writeText.mockReset().mockResolvedValue(undefined);
  localStorage.clear();
});

test("the main part copies the top three by default", async () => {
  const wrapper = button();
  expect(wrapper.get("button").text()).toBe("Copy top 3 links");
  await wrapper.get("button").trigger("click");
  await flushPromises();

  expect(writeText).toHaveBeenCalledWith(URLS.slice(0, 3).join("\n"));
  wrapper.unmount();
});

test("All from the menu copies every link and is remembered", async () => {
  const wrapper = button();
  await wrapper.get(".split-arrow").trigger("click");
  await wrapper
    .findAll("[role=menuitemradio]")
    .find((item) => item.text() === "All")!
    .trigger("click");
  expect(wrapper.find("[role=menu]").exists()).toBe(false);
  await wrapper.get("button").trigger("click");
  await flushPromises();

  expect(writeText).toHaveBeenCalledWith(URLS.join("\n"));
  expect(localStorage.getItem("jobs.copy")).toBe('"all"');
  wrapper.unmount();
});

test("a typed number sets how many", async () => {
  const wrapper = button();
  await wrapper.get(".split-arrow").trigger("click");
  await wrapper.get(".menu-custom input").setValue(2);
  await wrapper.get(".menu-custom").trigger("submit");

  expect(wrapper.get("button").text()).toBe("Copy top 2 links");
  wrapper.unmount();
});

test("Escape closes the menu", async () => {
  const wrapper = button();
  await wrapper.get(".split-arrow").trigger("click");
  await wrapper.get("[role=menu]").trigger("keydown", { key: "Escape" });

  expect(wrapper.find("[role=menu]").exists()).toBe(false);
  wrapper.unmount();
});
