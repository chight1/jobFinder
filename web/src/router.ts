import { createRouter, createWebHistory } from "vue-router";
import ActivityView from "./views/ActivityView.vue";
import BlacklistView from "./views/BlacklistView.vue";
import DataView from "./views/DataView.vue";
import HealthView from "./views/HealthView.vue";
import JobsView from "./views/JobsView.vue";
import JobView from "./views/JobView.vue";
import PacketView from "./views/PacketView.vue";
import SkillsView from "./views/SkillsView.vue";
import { savedJobsQuery } from "./jobs";

declare module "vue-router" {
  interface RouteMeta {
    title: string;
    /** A top-bar page: it stays alive while another page is shown (KeptPage). */
    kept?: true;
  }
}

const id = (route: { params: Record<string, unknown> }) => ({
  id: Number(route.params.id),
});

export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: "/", redirect: "/jobs" },
    {
      path: "/jobs",
      component: JobsView,
      meta: { title: "Jobs", kept: true },
      // A bare /jobs (the Jobs tab) opens with the filters of the last visit. Only on coming to the
      // page: a filter change while on it is a query change, which does not pass through here.
      beforeEnter: (to) => {
        const saved = Object.keys(to.query).length ? {} : savedJobsQuery();
        if (Object.keys(saved).length)
          return { path: to.path, query: saved, replace: true };
      },
    },
    {
      path: "/jobs/:id(\\d+)",
      component: JobView,
      props: id,
      meta: { title: "Job" },
    },
    {
      path: "/packets/:id(\\d+)",
      component: PacketView,
      props: id,
      meta: { title: "Packet" },
    },
    {
      path: "/skills",
      component: SkillsView,
      meta: { title: "Skills", kept: true },
    },
    {
      path: "/health",
      component: HealthView,
      meta: { title: "Health", kept: true },
    },
    {
      path: "/blacklist",
      component: BlacklistView,
      meta: { title: "Blacklist", kept: true },
    },
    {
      path: "/activity",
      component: ActivityView,
      meta: { title: "Activity", kept: true },
    },
    { path: "/data", component: DataView, meta: { title: "Data", kept: true } },
  ],
});

router.afterEach((to) => {
  document.title = `${to.meta.title} · jobFinder`; // a page may put a more exact title once its data loads
});
