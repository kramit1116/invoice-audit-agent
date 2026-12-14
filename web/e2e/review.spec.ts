import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("/queue");
});

test("a wrong password is refused", async ({ browser }) => {
  const page = await (await browser.newContext({ storageState: undefined })).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill("reviewer@example.test");
  await page.getByLabel("Password").fill("not the password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/login/);
});

test("queue shows money at risk and the pages have no serious accessibility violations", async ({
  page,
}) => {
  await expect(page.getByText("at risk").first()).toBeVisible();
  await expect(page.locator('a[href^="/invoices/"]').first()).toBeVisible();
  const result = await new AxeBuilder({ page }).analyze();
  expect(
    result.violations.filter((v) => v.impact === "serious" || v.impact === "critical"),
  ).toEqual([]);
});

test("a reviewer approves an invoice with the keyboard and it leaves the waiting list", async ({
  page,
}) => {
  const rows = page.locator('a[href^="/invoices/"]');
  await expect(rows.first()).toBeVisible();
  const href = await rows.first().getAttribute("href");
  await rows.first().click();
  await expect(page.getByRole("heading", { name: "Findings" })).toBeVisible();
  await page.getByRole("button", { name: /Approve/ }).click();
  const reason = page.getByRole("textbox").last();
  await expect(reason).toBeFocused();
  await reason.fill("Checked with the supplier: credit note already received.");
  await page.keyboard.press("Control+Enter");
  await expect(page.getByText("Approved", { exact: true }).first()).toBeVisible();
  await page.goto("/queue");
  await expect(page.locator(`a[href="${href}"]`)).toHaveCount(0);
});

test("the evaluation page shows stored results with their limits", async ({ page }) => {
  await page.goto("/evaluation");
  await expect(page.getByText("Perfect reading").first()).toBeVisible();
  await expect(page.getByText(/synthetic/i).first()).toBeVisible();
});
