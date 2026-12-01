import { mount } from "@vue/test-utils";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { defineComponent, h, nextTick, ref } from "vue";
import { onShownAgain, pageShownKey, pollWhileShown } from "./shown";

const POLL_MS = 1000;
const polled = vi.fn(async () => {});
const shownAgain = vi.fn();

const Page = defineComponent({
  setup() {
    onShownAgain(shownAgain);
    pollWhileShown(polled, POLL_MS);
    return () => h("p", "page");
  },
});

/** A page as KeptPage holds it, with a switch to hide and show it. */
function keptPage() {
  const shown = ref(true);
  mount(Page, { global: { provide: { [pageShownKey]: shown } } });
  return async (now: boolean) => {
    shown.value = now;
    await nextTick();
  };
}

beforeEach(() => {
  vi.useFakeTimers();
  polled.mockClear();
  shownAgain.mockClear();
});
afterEach(() => vi.useRealTimers());

test("polls while shown, the first time after the wait", async () => {
  keptPage();
  expect(polled).not.toHaveBeenCalled();

  await vi.advanceTimersByTimeAsync(POLL_MS * 3);
  expect(polled).toHaveBeenCalledTimes(3);
});

test("stops polling while hidden, and goes on when shown again", async () => {
  const show = keptPage();
  await show(false);
  await vi.advanceTimersByTimeAsync(POLL_MS * 3);
  expect(polled).not.toHaveBeenCalled();

  await show(true);
  await vi.advanceTimersByTimeAsync(POLL_MS);
  expect(polled).toHaveBeenCalledTimes(1);
});

test("a run that ends after the page was hidden does not go on polling", async () => {
  let finish = () => {};
  polled.mockImplementationOnce(
    () => new Promise<void>((resolve) => (finish = resolve)),
  );
  const show = keptPage();
  await vi.advanceTimersByTimeAsync(POLL_MS); // the run starts and does not end
  await show(false);
  finish();

  await vi.advanceTimersByTimeAsync(POLL_MS * 3);
  expect(polled).toHaveBeenCalledTimes(1);
});

test("onShownAgain skips the first showing", async () => {
  const show = keptPage();
  expect(shownAgain).not.toHaveBeenCalled();

  await show(false);
  await show(true);
  expect(shownAgain).toHaveBeenCalledTimes(1);
});

test("a page that is not kept polls all the time", async () => {
  mount(Page);

  await vi.advanceTimersByTimeAsync(POLL_MS * 2);
  expect(polled).toHaveBeenCalledTimes(2);
});
