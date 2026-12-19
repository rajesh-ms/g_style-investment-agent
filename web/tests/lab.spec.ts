import { expect, test, type Page } from "./journal";
import { execFileSync } from "node:child_process";
import path from "node:path";

async function openLab(page: Page, claim = "FY2") {
  await page.goto("/");
  const ask = page.getByRole("button", { name: "Ask", exact: true });
  await expect(ask).toBeEnabled();
  await ask.press("Enter");
  await page.getByLabel("Follow-up question").fill("Show the calculation");
  await page.getByRole("button", { name: "Preview follow-up" }).press("Enter");
  await page.getByRole("button", { name: "Confirm follow-up" }).press("Enter");
  await expect(page).toHaveURL(/&study=.+/);
  const lab = page.getByRole("region", { name: "Correction lab" });
  const report = lab.getByRole("button", { name: "Report a claim" });
  await expect(report).toBeEnabled();
  await report.press("Enter");
  await lab.getByLabel("Reported claim").selectOption(claim);
  await lab.getByLabel("Report category").selectOption("factual_error");
  await lab.getByLabel("What should we check?").fill(
    claim === "FY2" ? "Check the denominator." : "Check the proposed pricing explanation.");
  await lab.getByRole("button", { name: "Save report" }).press("Enter");
  await expect(lab.getByText("Awaiting owner review")).toBeVisible();
  return lab;
}

test("confirmed draft replays the sample figures with a link to the finding", async ({ page, journal }) => {
  const lab = await openLab(page, "pricing-draft");
  const receipt = lab.getByRole("article", { name: "Claim receipt" });
  await expect(receipt).toContainText("Blocked draft");
  await receipt.getByText("Receipt ID and references", { exact: true }).click();
  const id = await receipt.locator("details code").first().innerText();
  expect(id).toMatch(/^[a-f0-9]{64}$/);
  const root = path.resolve(__dirname, "../..");
  const python = path.join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  execFileSync(python, ["-B", "-m", "research.owner", "--db", journal,
    "adjudicate", id, "confirmed", "--ref", "sample:FY2#/operating_income",
    "--reason", "The sample figures contain no management statement."], { cwd: root });
  await lab.getByRole("button", { name: "Refresh history" }).press("Enter");
  await expect(receipt).toContainText("Owner confirmed the report");
  await lab.getByRole("button", { name: "Create candidate" }).press("Enter");
  await lab.getByRole("button", { name: "Preview evaluation" }).press("Enter");
  await lab.getByRole("button", { name: "Run offline comparison" }).press("Enter");
  await expect(lab.getByText("Pending owner decision")).toBeVisible();
  await page.reload();
  const review = lab.getByRole("article", { name: "Candidate review" });
  await expect(review.getByRole("link", { name: "Owner finding" })).toHaveAttribute("href", `#receipt-${id}`);
  await expect(review).toContainText("Operating margin: 18% → 20%. Explanation withheld.");
  await expect(review).toContainText("Pricing raised operating margin.");
});

test("claim receipt, fictional controls and pending decision survive reload", async ({ page }) => {
  const lab = await openLab(page);
  const receipt = lab.getByRole("article", { name: "Claim receipt" });
  await expect(receipt).toContainText("25 / 125");
  await expect(receipt).not.toContainText("18 / 100");
  await lab.getByRole("button", { name: "Create candidate" }).press("Enter");
  await lab.getByRole("button", { name: "Preview evaluation" }).press("Enter");
  await lab.getByRole("button", { name: "Run offline comparison" }).press("Enter");
  await expect(lab.getByText("Pending owner decision")).toBeVisible();
  await expect(lab.getByText("Pricing raised operating margin.", { exact: true })).toBeVisible();
  await expect(lab.getByText("Blocked unsupported draft").first()).toBeVisible();
  await expect(lab.getByRole("button", { name: /approve|activate|rollback/i })).toHaveCount(0);
  await page.setViewportSize({ width: 360, height: 800 });
  await page.reload();
  await expect(receipt).toContainText("Check the denominator.");
  await expect(lab.getByText("Awaiting owner review")).toBeVisible();
  await expect(lab.getByText("Pending owner decision")).toBeVisible();
  await expect(lab.getByRole("table", { name: "Holdout" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

test("model preview excludes the report and failed history checks clear the review", async ({ page }) => {
  const lab = await openLab(page);
  await lab.getByRole("button", { name: "Create candidate" }).click();
  await lab.getByLabel("Evaluation mode").selectOption("copilot");
  await lab.getByRole("button", { name: "Preview evaluation" }).click();
  const outbound = lab.getByLabel("Fictional outbound requests");
  await expect(outbound).toContainText("propose_attribution");
  await expect(outbound).not.toContainText("Check the denominator.");
  await lab.getByLabel("Evaluation mode").selectOption("replay");
  await expect(outbound).toHaveCount(0);
  await page.route("**/api/desk/lab/history/*", route => route.fulfill({ status: 409 }));
  await lab.getByRole("button", { name: "Refresh history" }).click();
  await expect(lab.getByRole("alert")).toContainText("could not be verified");
  await expect(lab.getByRole("article")).toHaveCount(0);
});
