<script setup lang="ts">
import { ref } from "vue";
import { announce } from "../announce";
import { api, type BlacklistEntry } from "../api/client";
import { onShownAgain } from "../shown";

// Employers blacklisted from a job card. Removing one brings its jobs back where they were. Each
// employer's company boards are listed with their state: not collected (only blacklisted employers
// post there) or still collected (another employer posts there too).
const entries = ref<BlacklistEntry[] | null>(null);
const failed = ref(false);
const busy = ref<string | null>(null);

async function load() {
  try {
    const { data } = await api.GET("/blacklist");
    failed.value = !data;
    if (data) entries.value = data;
  } catch {
    failed.value = true; // the server is down or restarting
  }
}
load();
onShownAgain(load);

async function remove(entry: BlacklistEntry) {
  busy.value = entry.company_norm;
  try {
    const { data } = await api.POST("/blacklist/remove", {
      body: { company_norm: entry.company_norm },
    });
    if (!data) return;
    const boards = data.boards_unblocked
      ? `, ${data.boards_unblocked} ${data.boards_unblocked === 1 ? "board" : "boards"} collected again`
      : "";
    announce(
      `${entry.company} is off the blacklist: ${data.restored} ${data.restored === 1 ? "job" : "jobs"} back${boards}`,
    );
    await load();
  } catch {
    // The server is down or restarting; clicking again retries.
  } finally {
    busy.value = null;
  }
}

const day = (iso: string) => iso.slice(0, 10);
</script>

<template>
  <header class="view-head"><h1>Blacklist</h1></header>

  <p v-if="failed" class="empty">
    The server did not answer. Is jobfinder serve running?
  </p>
  <template v-else-if="entries">
    <p v-if="!entries.length" class="empty">
      No employers blacklisted. A job card's Blacklist button adds one.
    </p>
    <div v-else class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Employer</th>
            <th>Added</th>
            <th>Jobs hidden</th>
            <th>Company boards</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="entry in entries" :key="entry.company_norm">
            <td>{{ entry.company }}</td>
            <td>{{ day(entry.added_at) }}</td>
            <td>{{ entry.hidden }}</td>
            <td class="boards">
              <span
                v-for="board in entry.boards"
                :key="`${board.ats}/${board.slug}`"
                class="chip board"
                :class="board.blocked ? 'blocked' : 'collected'"
                :title="
                  board.blocked
                    ? 'No run asks this board again'
                    : 'Another employer also posts on this board, so it is still collected'
                "
              >
                {{ board.ats }}: {{ board.slug }} ·
                {{ board.blocked ? "not collected" : "still collected" }}
              </span>
            </td>
            <td>
              <button
                type="button"
                :disabled="busy === entry.company_norm"
                @click="remove(entry)"
              >
                Remove
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </template>
</template>
