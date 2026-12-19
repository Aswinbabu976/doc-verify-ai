import { test, expect } from "@playwright/test";
import path from "node:path";
import { randomUUID } from "node:crypto";

test("applicant uploads a PDF and reviewer records a decision", async ({ page }) => {
  const email = `applicant-${randomUUID()}@example.test`;
  const password = "applicant-test-password";
  await page.goto("/");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Register", exact: true }).click();
  await expect(page.getByText("Account created. You can now sign in.")).toBeVisible();
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("button", { name: "Create application", exact: true }).click();
  await expect(page.getByText("Application created. You can upload a PDF below.")).toBeVisible();
  await page.getByLabel("PDF file (maximum 10 MB)").setInputFiles(
    path.resolve("../backend/tests/fixtures/evaluation/valid.pdf"),
  );
  await page.getByRole("button", { name: "Upload PDF", exact: true }).click();
  await expect(page.getByText("Uploaded valid.pdf successfully.")).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByLabel("Email").fill("reviewer@example.test");
  await page.getByLabel("Password").fill("reviewer-test-password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("button", { name: "Refresh reviewer queue" }).click();
  const application = page.locator("article.review-item").filter({ hasText: email });
  await expect(application).toBeVisible();
  await application.getByRole("button", { name: "Load documents" }).click();
  await expect(application.getByText("valid.pdf", { exact: true })).toBeVisible();
  await application.getByRole("button", { name: "Read PDF with AI" }).click();
  await expect(application.getByText("What the app read from this PDF")).toBeVisible();
  await application.getByRole("button", { name: "Generate AI verification report" }).click();
  await expect(application.getByText("AI verification report", { exact: true })).toBeVisible();
  await application.getByLabel("Reason for final decision").fill("Synthetic test review completed.");
  await application.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("Decision recorded: application approved.")).toBeVisible();
});
