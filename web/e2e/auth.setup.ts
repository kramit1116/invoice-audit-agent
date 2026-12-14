import { expect, test as setup } from "@playwright/test";

// One sign-in for the whole run, because the API limits sign-in attempts per minute.
setup("sign in as the demo reviewer", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill("reviewer@example.test");
  await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD ?? "demo-reviewer-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/queue");
  await expect(page.getByText("at risk").first()).toBeVisible();
  await page.context().storageState({ path: ".auth/reviewer.json" });
});
