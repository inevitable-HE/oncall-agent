import { expect, test } from "@playwright/test";

const SEED_DOC = "支付服务告警处理手册.md";

test.beforeAll(async ({ request }) => {
  // 种子数据：上传预置 Runbook（E2E 演示前提）
  const fs = await import("node:fs");
  const content = fs.readFileSync("../../data/knowledge/payment-service-runbook-v2.md");
  const form = new FormData();
  form.append("file", new Blob([content], { type: "text/markdown" }), SEED_DOC);
  const resp = await request.post("http://localhost:8000/api/v1/documents/upload", { multipart: { file: { name: SEED_DOC, mimeType: "text/markdown", buffer: content } } });
  expect(resp.ok()).toBeTruthy();
  // 预热检索：强制全新 Milvus 集合完成 load/index，避免首次检索竞态（collection released）
  const warm = await request.post("http://localhost:8000/api/v1/rag/query", {
    data: { query: "数据库连接池", debug: true },
  });
  expect(warm.ok()).toBeTruthy();
});

test("E-01 知识库：上传 → 列表 → 版本详情", async ({ page }) => {
  await page.goto("/knowledge");
  await expect(page.getByText(SEED_DOC)).toBeVisible();
  await page.getByText(SEED_DOC).click();
  await expect(page.getByText("ready", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("chunks")).toBeVisible();
});

test("E-02 对话：SSE 流式（token/工具事件/引用）", async ({ page }) => {
  await page.goto("/chat");
  await page.getByPlaceholder("输入消息，例如：订单服务当前状态以及相关处理手册").fill("支付服务的处理手册");
  await page.getByRole("button", { name: "发送" }).click();
  // 工具事件
  await expect(page.getByText("query_knowledge_base").first()).toBeVisible({ timeout: 15_000 });
  // 回答（token 渐进）：Stub 直接回答 或 循环上限安全收尾（气泡为 span.bg-slate-100）
  await expect(page.locator("span.bg-slate-100").filter({ hasText: /Stub|已到达工具调用上限/ }).first()).toBeVisible({ timeout: 20_000 });
  // 引用（同一文档可多条分片引用）
  await expect(page.getByText("引用（Citations）")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(SEED_DOC).first()).toBeVisible();
});

test("E-03 对话：无关问题 → 无引用回答（证据不足语义由真实模型判定，Stub 回答随输入变化）", async ({ page }) => {
  await page.goto("/chat");
  await page.getByPlaceholder("输入消息，例如：订单服务当前状态以及相关处理手册").fill("今天天气怎么样");
  await page.getByRole("button", { name: "发送" }).click();
  // 流式回答气泡出现（Stub 回答随输入变化，非硬编码）
  await expect(page.locator("span.bg-slate-100").filter({ hasText: "（Stub回答）" }).first()).toBeVisible({ timeout: 20_000 });
  // 无关主题不应产生引用
  await expect(page.getByText("引用（Citations）")).toHaveCount(0);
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
