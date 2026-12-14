import { expect, test as setup } from "@playwright/test";

// One sign-in for the whole run, because the API limits sign-in attempts per minute.
setup("sign in as the demo reviewer", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill("reviewer@example.test");
  await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD ?? "demo-reviewer-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/queue");
  // The worker reads the demo invoices in the background; wait until some are waiting for a person.
  await expect(page.locator('a[href^="/invoices/"]').first()).toBeVisible({ timeout: 120_000 });
  await page.context().storageState({ path: ".auth/reviewer.json" });
});
