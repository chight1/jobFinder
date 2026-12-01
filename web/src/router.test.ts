import { beforeEach, expect, test } from "vitest";
import { router } from "./router";

beforeEach(async () => {
  localStorage.clear();
  await router.push("/health");
});

test("a bare /jobs opens with the filters of the last visit", async () => {
  localStorage.setItem("jobs.query", JSON.stringify({ status: "applied" }));
  await router.push("/jobs");

  expect(router.currentRoute.value.fullPath).toBe("/jobs?status=applied");
});

test("a /jobs link with its own filters keeps them", async () => {
  localStorage.setItem("jobs.query", JSON.stringify({ status: "applied" }));
  await router.push("/jobs?skill=python");

  expect(router.currentRoute.value.fullPath).toBe("/jobs?skill=python");
});

test("a bare /jobs with nothing saved stays bare", async () => {
  await router.push("/jobs");

  expect(router.currentRoute.value.fullPath).toBe("/jobs");
});
