import { inject, onUnmounted, watch, type InjectionKey, type Ref } from "vue";

// For the pages that stay in the document while another is shown (KeptPage): what to do when one is
// shown again, and work that should stop while it is hidden. A page that is not kept is always shown.

/** Whether the page is the one on screen. KeptPage provides it. */
export const pageShownKey: InjectionKey<Ref<boolean>> = Symbol("page shown");

function onShownChange(callback: (shown: boolean) => void): void {
  const shown = inject(pageShownKey, null);
  if (shown) watch(shown, callback);
}

/** Runs each time the page is shown again after another page, not the first time it is shown.
 * The page still has its old data then, so this is where it asks for fresh data. */
export function onShownAgain(callback: () => void): void {
  onShownChange((shown) => {
    if (shown) callback();
  });
}

/** Runs the task again and again while the page is shown, each run everyMs after the one before
 * finished. The first run is everyMs from now, and from when the page is shown again. */
export function pollWhileShown(
  task: () => Promise<void>,
  everyMs: number,
): void {
  let timer: number | undefined;
  let round = 0; // goes up at every start and stop, so a run that ends after a stop does not go on

  function waitThenRun(mine: number) {
    timer = window.setTimeout(async () => {
      await task();
      if (mine === round) waitThenRun(mine);
    }, everyMs);
  }
  const start = () => waitThenRun(++round);
  const stop = () => {
    round++;
    window.clearTimeout(timer);
  };

  start();
  onShownChange((shown) => (shown ? start() : stop()));
  onUnmounted(stop);
}
