import { expect, test, type Page } from "@playwright/test";

const FLAG = "flag{b4se64_is_n0t_encryption}";
const NOTE = Buffer.from(FLAG).toString("base64");

async function start(page: Page, title: string, category = "Crypto") {
  await page.goto("/");
  await page.getByRole("button", { name: "Create a new account" }).click();
  await page.getByLabel("Email").fill(`u${Date.now()}${Math.floor(Math.random() * 1e6)}@example.com`);
  await page.getByLabel("Password").fill("correct horse battery");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("dialog", { name: "For authorized CTFs and lab use only" })).toBeVisible();
  await page.keyboard.press("Escape"); // the notice cannot be skipped
  await page.getByRole("button", { name: "I understand and agree" }).click();
  await page.getByRole("main").getByRole("button", { name: "New challenge" }).click();
  await page.getByLabel("Name").fill(title);
  await page.getByText(category, { exact: true }).click();
  await page.getByRole("button", { name: "Create challenge" }).click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
}

test("upload, solve, and export", async ({ page }) => {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && !m.text().includes("401")) problems.push(m.text()); });

  await start(page, "Baby base");
  await page.locator("input[type=file]").setInputFiles({ name: "note.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE) });
  await expect(page.getByText("ASCII text", { exact: false }).first()).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: /note\.txt/ }).click();
  await expect(page.getByText(/Entropy [\d.]+ of 8/)).toBeVisible();
  await page.getByRole("button", { name: "Show hex" }).click();
  await expect(page.getByText("00000000", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();

  await page.getByLabel("Message").fill("What does this note say?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByTestId("flag")).toContainText(FLAG, { timeout: 30_000 });
  await expect(page.getByTestId("step")).toHaveCount(3);
  await page.getByTestId("step").nth(1).getByRole("button").first().click();
  await expect(page.getByText("Hypothesis")).toBeVisible();
  await expect(page.getByTestId("agent-terminal")).toContainText("decode auto");
  await page.screenshot({ path: "test-results/solved.png" });

  for (const [name, start_] of [["Markdown writeup", "# Baby base"], ["PDF writeup", "%PDF"]] as const) {
    const download = page.waitForEvent("download");
    await page.getByRole("link", { name }).click();
    const stream = await (await download).createReadStream();
    let body = "";
    for await (const chunk of stream) body += chunk.toString("latin1");
    expect(body.startsWith(start_)).toBe(true);
  }

  await page.reload(); // everything is stored
  await expect(page.getByTestId("flag")).toContainText(FLAG);
  await page.getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByText("1 of 1").first()).toBeVisible();
  await page.screenshot({ path: "test-results/dashboard.png", fullPage: true });
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page.getByText("Docker and both images are ready.")).toBeVisible();
  await page.screenshot({ path: "test-results/settings.png", fullPage: true });
  expect(problems).toEqual([]);
});

test("shell, stop, resume, reset, and targets", async ({ page }) => {
  await start(page, "Slow one", "Misc");
  await page.getByRole("tab", { name: "Your shell" }).click();
  const shell = page.getByTestId("shell");
  await expect(shell).toContainText("ctf@forge", { timeout: 30_000 });
  await page.keyboard.type("echo $((6*7))-ok\n");
  await expect(shell).toContainText("42-ok");

  await page.getByLabel("Message").fill("slow please");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("step")).toHaveCount(1);
  await page.getByRole("button", { name: "Stop agent" }).click();
  await expect(page.getByRole("button", { name: "Resume" })).toBeVisible({ timeout: 20_000 });

  await page.getByRole("button", { name: "Reset sandbox" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Reset sandbox" }).click();
  await expect(page.getByText("Sandbox off")).toBeVisible({ timeout: 20_000 });

  await page.getByRole("tab", { name: /Network/ }).click();
  await page.getByLabel("Host and port").fill("127.0.0.1:80");
  await expect(page.getByRole("button", { name: "Allow target" })).toBeDisabled();
  await page.getByLabel("I am authorized to test this target").check();
  await page.getByRole("button", { name: "Allow target" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "CTF-Forge machine" })).toBeVisible();
});

test("chat mode, theme, and phone layout", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await start(page, "Phone", "Misc");
  await page.getByRole("radio", { name: "Chat" }).click();
  await page.getByLabel("Message").fill("What is base64?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("turns bytes into text")).toBeVisible();
  await expect(page.getByRole("button", { name: "Copy" })).toBeVisible();
  await page.getByRole("button", { name: "Switch theme" }).click();
  await expect(page.locator("html")).toHaveClass("light");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: "test-results/phone.png" });
});
