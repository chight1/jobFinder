<script setup lang="ts">
import { ref, watch } from "vue";
import { RouterLink, useRoute } from "vue-router";
import { api, type SkillsPage, type SkillsQuery } from "../api/client";
import FilterBar from "../components/FilterBar.vue";
import LevelPicker from "../components/LevelPicker.vue";
import { saveQuery } from "../filters";
import { skillLink } from "../jobs";
import { onShownAgain } from "../shown";

// Every skill the jobs name, most common first, with your level beside each. The jobs table's filters,
// in the rail, choose which jobs are counted. As on the jobs table, the choice lives in the query
// string and this browser remembers the last one, so a bare /skills (the Skills tab) opens where the
// last visit left off (the router does that).
const route = useRoute();

const page = ref<SkillsPage | null>(null);
const failed = ref(false);

async function load() {
  try {
    const { data } = await api.GET("/skills", {
      params: { query: route.query as SkillsQuery },
    });
    failed.value = !data;
    if (data) page.value = data;
  } catch {
    failed.value = true; // the server is down or restarting
  }
}
watch(
  () => route.query,
  (query) => {
    saveQuery("skills", query);
    load();
  },
  { immediate: true },
);
onShownAgain(load);

const newName = ref("");
const newLevel = ref(2);
async function addSkill() {
  const { response } = await api.POST("/skills/level", {
    body: { name: newName.value, level: newLevel.value },
  });
  if (!response.ok) return;
  newName.value = "";
  await load(); // the new skill shows in whichever table it belongs to
}

// The jobs table under this page's filters, narrowed to one skill: the jobs its row counted.
const jobsLink = (key: string) => skillLink(key, route.query);
const percent = (share: number) => `${(share * 100).toFixed(1)}%`;
</script>

<template>
  <!-- The same rail as the jobs table: filters on the left, on top on a narrow window. -->
  <div class="rail-layout">
    <aside class="filter-rail" aria-label="Filters">
      <FilterBar v-if="page" :filters="page.filters" />
    </aside>

    <div>
      <header class="view-head">
        <h1>
          Skills
          <span v-if="page" class="count"
            >{{ page.skills.length }} across {{ page.job_count }} jobs</span
          >
        </h1>
      </header>

      <p v-if="failed" class="empty">
        The server did not answer. Is jobfinder serve running?
      </p>

      <form class="search add-skill" @submit.prevent="addSkill">
        <input
          v-model="newName"
          placeholder="Add a skill to your profile"
          aria-label="Skill name"
          required
        />
        <select v-model.number="newLevel" aria-label="Level">
          <option
            v-for="value in page?.levels.filter(Boolean)"
            :key="value"
            :value="value"
          >
            {{ value }}
          </option>
        </select>
        <button>Add</button>
      </form>

      <template v-if="page">
        <p v-if="!page.skills.length" class="empty">
          No skills: no job the model has read matches the filters.
        </p>
        <template v-else>
          <div class="table-wrap">
            <table class="data skills-table">
              <thead>
                <tr>
                  <th>Skill</th>
                  <th>Jobs</th>
                  <th>Share of jobs</th>
                  <th>Main language</th>
                  <th>Your level</th>
                  <th>Avg score of its jobs</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="skill in page.skills" :key="skill.key">
                  <td>
                    <RouterLink :to="jobsLink(skill.key)">{{
                      skill.name
                    }}</RouterLink>
                  </td>
                  <td>{{ skill.jobs }}</td>
                  <td>
                    <span
                      class="bar"
                      :style="{ '--share': percent(skill.share) }"
                    ></span>
                    {{ Math.round(skill.share * 100) }}%
                  </td>
                  <td>{{ skill.main || "" }}</td>
                  <td>
                    <LevelPicker
                      :name="skill.key"
                      :level="skill.level"
                      :levels="page.levels"
                    />
                  </td>
                  <td>
                    {{
                      skill.avg_score == null ? "" : Math.round(skill.avg_score)
                    }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="meta">
            Spellings are merged ("JS" counts as JavaScript). "Main language" is
            how many of those jobs name it as the primary language. Levels: 3
            strong, 2 working, 1 could pick it up, — not in your profile. A
            change saves to profile.toml and rescores the jobs.
          </p>
        </template>

        <section v-if="page.unseen.length">
          <h2>In your profile, in none of these jobs</h2>
          <table class="data skills-table">
            <tbody>
              <tr v-for="skill in page.unseen" :key="skill.name">
                <td>{{ skill.name }}</td>
                <td>
                  <LevelPicker
                    :name="skill.name"
                    :level="skill.level"
                    :levels="page.levels"
                  />
                </td>
              </tr>
            </tbody>
          </table>
        </section>
      </template>
    </div>
  </div>
</template>
