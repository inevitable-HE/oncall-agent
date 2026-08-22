import { expect, test } from "@playwright/test";

const SEED_DOC = "支付服务告警处理手册.md";

test.beforeAll(async ({ request }) => {
  // 种子数据：上传预置 Runbook（E2E 演示前提；重复上传幂等 skipped）
  const fs = await import("node:fs");
  const content = fs.readFileSync("../../data/knowledge/payment-service-runbook-v2.md");
  const resp = await request.post("http://localhost:8000/api/v1/documents/upload", { multipart: { file: { name: SEED_DOC, mimeType: "text/markdown", buffer: content } } });
  expect(resp.ok()).toBeTruthy();
  // 预热检索：强制全新 Milvus 集合完成 load/index，避免首次检索竞态（collection released）
  const warm = await request.post("http://localhost:8000/api/v1/rag/query", {
    data: { query: "数据库连接池", debug: true },
  });
  expect(warm.ok()).toBeTruthy();
});

test("E-01 知识库：上传 → 列表 → 版本详情 → 删除", async ({ page }) => {
  await page.goto("/knowledge");
  await expect(page.getByText(SEED_DOC).first()).toBeVisible();
  await page.getByText(SEED_DOC).first().click();
  await expect(page.getByText("ready", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("chunks")).toBeVisible();
  // 删除按钮存在（U-3）
  await expect(page.getByRole("button", { name: "删除" }).first()).toBeVisible();
});

test("E-02 对话：SSE 流式（token/工具事件/引用/历史恢复）", async ({ page }) => {
  await page.goto("/chat");
  await page.getByPlaceholder("输入消息…（Enter 发送）").fill("支付服务的处理手册");
  await page.getByRole("button", { name: "发送" }).click();
  // 工具事件
  await expect(page.getByText("query_knowledge_base").first()).toBeVisible({ timeout: 15_000 });
  // 回答气泡（U-4 新样式：div.bg-slate-100）
  await expect(page.locator("div.bg-slate-100").filter({ hasText: /处理|连接池|手册/ }).first()).toBeVisible({ timeout: 30_000 });
  // 引用面板
  await expect(page.getByText(/^引用 \d+$/).first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(SEED_DOC).first()).toBeVisible();
  // 会话历史（U-2）：切换页签后历史仍在
  await page.getByRole("link", { name: "知识库" }).click();
  await page.getByRole("link", { name: "智能对话" }).click();
  await expect(page.locator("div.bg-slate-100").filter({ hasText: /处理|连接池|手册/ }).first()).toBeVisible({ timeout: 15_000 });
});

test("E-03 对话：无关问题 → 无引用回答", async ({ page }) => {
  await page.goto("/chat");
  await page.getByPlaceholder("输入消息…（Enter 发送）").fill("今天天气怎么样");
  await page.getByRole("button", { name: "发送" }).click();
  await expect(page.locator("div.bg-slate-100").filter({ hasText: /回答|天气|Stub|上限/ }).first()).toBeVisible({ timeout: 30_000 });
  // 无关主题不应产生引用面板
  await expect(page.getByText(/^引用 \d+$/)).toHaveCount(0);
});

test("E-04 运维：dry_run 任务全轨迹（plan→steps→report）", async ({ page, request }) => {
  const resp = await request.post("http://localhost:8000/api/v1/ops/tasks", {
    data: { service: "payment-service", alert_type: "high_error_rate", severity: "critical", dry_run: true },
  });
  const { task_id } = await resp.json();
  await page.goto("/ops");
  await page.locator('input[placeholder="task_id"]').fill(task_id);
  await page.getByRole("button", { name: "加载" }).click();
  await expect(page.getByText("plan_created").first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("step_started").first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("结构化报告")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(/root_cause/)).toBeVisible();
});

test("E-05 运维：审批闭环（approval_required → 审批 → resume → report）", async ({ page, request }) => {
  const resp = await request.post("http://localhost:8000/api/v1/ops/tasks", {
    data: { service: "payment-service", alert_type: "high_error_rate", severity: "critical", dry_run: false },
  });
  const { task_id } = await resp.json();
  await page.goto("/ops");
  await page.locator('input[placeholder="task_id"]').fill(task_id);
  await page.getByRole("button", { name: "加载" }).click();
  await expect(page.getByText("approval_required").first()).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: "审批执行" }).click();
  await expect(page.getByText("结构化报告")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(/completed/).first()).toBeVisible({ timeout: 20_000 });
});

test("E-06 导航：三 Tab 可切换", async ({ page }) => {
  await page.goto("/chat");
  await page.getByRole("link", { name: "知识库" }).click();
  await expect(page).toHaveURL(/\/knowledge/);
  await page.getByRole("link", { name: "运维中心" }).click();
  await expect(page).toHaveURL(/\/ops/);
  await page.getByRole("link", { name: "智能对话" }).click();
  await expect(page).toHaveURL(/\/chat/);
});
