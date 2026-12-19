import { expect, test } from "./journal";

test("the desk only proxies local hosts and same-origin browser writes", async ({ context, baseURL }) => {
  const api = context.request;
  const read = "/api/filing-sets";
  const write = "/api/runs";
  const data = { intent: "margin_change", decision_at: "2026-02-02T00:00:00Z" };
  expect((await api.get(read)).status()).toBe(200);
  expect((await api.get(read, { headers: { Host: "example.invalid" } })).status()).toBe(400);
  for (const origin of ["null", "https://example.invalid", "http://localhost:9010"]) {
    expect((await api.post(write, { data, headers: { Origin: origin } })).status()).toBe(403);
  }
  expect((await api.post(write, { data, headers: { "Sec-Fetch-Site": "cross-site" } })).status()).toBe(403);
  expect((await api.post(write, { data, headers: { Origin: baseURL! } })).status()).toBe(201);
});
