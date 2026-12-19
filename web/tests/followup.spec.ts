import { expect, test, type Page } from "./journal";

const why = "why did operating margin change?";

async function openRun(page: Page, archived = false) {
  await page.goto("/");
  if (archived) {
    await page.getByRole("combobox", { name: "Source", exact: true }).selectOption("example-02");
    await page.getByLabel("Decision time (UTC)").fill("2025-05-03T05:00:00");
  }
  const ask = page.getByRole("button", { name: "Ask", exact: true });
  await expect(ask).toBeEnabled();
  await ask.press("Enter");
  await expect(page.getByText(archived ? "12.0%" : "20.0%", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Follow-up question")).toBeVisible();
  return page.url();
}

async function preview(page: Page, question: string) {
  await page.getByLabel("Follow-up question").fill(question);
  await page.getByRole("button", { name: "Preview follow-up" }).press("Enter");
  const confirm = page.getByRole("button", { name: "Confirm follow-up" });
  await expect(confirm).toBeVisible();
  return confirm;
}

test("local follow-up reopens and replays the saved attribution without resubmission", async ({ page }) => {
  const parent = await openRun(page, true);
  const posts: string[] = [];
  page.on("request", req => {
    if (req.method() === "POST") posts.push(new URL(req.url()).pathname);
  });
  const confirm = await preview(page, why);
  await expect(page.getByLabel("Follow-up mode")).toHaveValue("local");
  expect(posts).toEqual(["/api/desk/followups/preview"]);
  await confirm.press("Enter");
  const answer = page.getByRole("region", { name: "Follow-up answer" });
  await expect(answer).toContainText(why);
  await expect(answer).toContainText(/lower freight costs per unit/i);
  await expect(answer.getByText(/#margin-change$/)).toBeVisible();
  const study = new URL(page.url()).searchParams.get("study");
  expect(study).toBeTruthy();
  await expect(page).toHaveURL(`${parent}&study=${study}`);
  await page.reload();
  await expect(answer).toContainText(/lower freight costs per unit/i);
  await expect(answer.getByText(/#margin-change$/)).toBeVisible();
  await page.getByRole("button", { name: "Replay follow-up" }).press("Enter");
  await expect(page.getByText("Follow-up replay matched.")).toBeVisible();
  await expect(answer).toContainText(why);
  expect(posts).toEqual(["/api/desk/followups/preview", "/api/desk/followups", `/api/desk/studies/${study}/replay`]);
  await page.getByRole("link", { name: "Parent run" }).click();
  await expect(page).toHaveURL(parent);
  await expect(answer).toHaveCount(0);
});

test("Copilot shows the exact outbound context and edits revoke confirmation on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await openRun(page);
  const submissions: string[] = [];
  page.on("request", req => {
    if (req.url().endsWith("/api/desk/followups")) submissions.push(req.url());
  });
  const mode = page.getByLabel("Follow-up mode");
  await mode.selectOption("copilot");
  const response = page.waitForResponse("**/api/desk/followups/preview");
  const confirm = await preview(page, why);
  const { outbound, model } = await (await response).json();
  expect(outbound).toBeTruthy();
  await expect(page.getByText(model, { exact: true })).toBeVisible();
  const payload = page.getByLabel("Outbound payload");
  expect(JSON.parse(await payload.innerText())).toEqual(outbound);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.getByLabel("Follow-up question").fill("show the calculation");
  await expect(payload).toHaveCount(0);
  await expect(confirm).toHaveCount(0);
  await preview(page, why);
  await mode.selectOption("local");
  await expect(confirm).toHaveCount(0);
  expect(submissions).toEqual([]);
});

test("a lost follow-up response retries the same submission and keeps independent drafts", async ({ page }) => {
  const parent = await openRun(page);
  await page.getByRole("button", { name: "Report an issue" }).click();
  await page.getByLabel("Note").fill("Check FY1");
  const confirm = await preview(page, why);
  await page.getByLabel("Note").clear();
  page.once("dialog", dialog => dialog.dismiss());
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByLabel("Follow-up question")).toHaveValue(why);
  await expect(page).toHaveURL(parent);
  await page.getByLabel("Note").fill("Check FY2");
  const attempts: string[] = [];
  page.on("request", req => {
    if (req.url().endsWith("/api/desk/followups")) attempts.push(req.postDataJSON().submission_id);
  });
  await page.route("**/api/desk/followups", async route => {
    const saved = await route.fetch();
    expect(saved.ok()).toBeTruthy();
    await route.abort();
  }, { times: 1 });
  await confirm.click();
  await page.getByRole("button", { name: "Retry follow-up" }).click();
  const answer = page.getByRole("region", { name: "Follow-up answer" });
  await expect(answer).toContainText(/20\.0%/);
  await expect(answer).toContainText(/no eligible management explanation/i);
  expect(attempts[0]).toMatch(/^[\da-f-]{36}$/);
  expect(attempts).toEqual([attempts[0], attempts[0]]);
  page.once("dialog", dialog => dialog.dismiss());
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByLabel("Note")).toHaveValue("Check FY2");
  await expect(answer).toBeVisible();
});

test("an unsupported question replaces the previous follow-up without carrying over figures", async ({ page }) => {
  const parent = await openRun(page);
  const answer = page.getByRole("region", { name: "Follow-up answer" });
  await (await preview(page, "show the calculation")).click();
  await expect(answer).toContainText("25 / 125");
  const confirm = await preview(page, "Place an order");
  await expect(answer).toHaveCount(0);
  await expect(page).toHaveURL(parent);
  await confirm.click();
  await expect(answer).toContainText("Abstained");
  await expect(answer).not.toContainText(/25 \/ 125|sample:FY|20\.0%/);
  await page.getByLabel("Decision time (UTC)").fill("2026-02-01T14:59:59");
  await expect(page).not.toHaveURL(/\?run=/);
  await expect(page.getByLabel("Follow-up question")).toHaveCount(0);
  await expect(answer).toHaveCount(0);
});

test("a study cannot be shown under a different verified parent", async ({ page }) => {
  await openRun(page);
  await (await preview(page, "show the calculation")).click();
  await expect(page).toHaveURL(/&study=.+/);
  const study = new URL(page.url()).searchParams.get("study");
  const other = await openRun(page);
  await page.goto(`${other}&study=${study}`);
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/could not be verified/i);
  await expect(page.getByText(/18\.0%|20\.0%|sample:FY/)).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Parent run" })).toHaveAttribute("href", new URL(other).search);
});

test("reopening rejects a changed parent digest even when the run ID matches", async ({ page }) => {
  await openRun(page);
  await (await preview(page, "show the calculation")).click();
  await expect(page).toHaveURL(/&study=.+/);
  await page.route("**/api/desk/studies/*", async route => {
    const response = await route.fetch();
    const study = await response.json();
    await route.fulfill({ response, json: { ...study, parent_digest: "changed" } });
  });
  await page.reload();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/could not be verified/i);
  await expect(page.getByText(/18\.0%|20\.0%|sample:FY/)).toHaveCount(0);
});

test("an injected replay 409 clears the study, parent metrics and open evidence", async ({ page }) => {
  await openRun(page);
  await (await preview(page, "show the calculation")).click();
  await expect(page.getByRole("region", { name: "Follow-up answer" })).toBeVisible();
  await page.getByRole("button", { name: "Show calculation", exact: true }).click();
  await expect(page.getByText("18 / 100", { exact: true }).first()).toBeVisible();
  await page.route("**/api/desk/studies/*/replay", route => route.fulfill({ status: 409 }));
  await page.getByRole("button", { name: "Replay follow-up" }).click();
  await expect(page.getByText("Replay could not be verified.")).toBeVisible();
  await expect(page.getByRole("region", { name: "Follow-up answer" })).toHaveCount(0);
  await expect(page.getByText(/18\.0%|20\.0%|sample:FY|18 \/ 100/)).toHaveCount(0);
});
