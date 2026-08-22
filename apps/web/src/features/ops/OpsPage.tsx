import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, type OpsReport, type OpsTaskDetail } from "../../api/client";
import { Badge, statusTone } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Card, CardTitle } from "../../components/ui/card";
import { useOpsEvents } from "./useOpsEvents";

export function OpsPage() {
  const [taskId, setTaskId] = useState("");
  const [form, setForm] = useState({ service: "payment-service", alert_type: "high_error_rate", severity: "critical", dry_run: false });
  const [creating, setCreating] = useState(false);
  const [activeTask, setActiveTask] = useState<string | null>(null);

  const task = useQuery({
    queryKey: ["ops-task", activeTask],
    queryFn: () => api<OpsTaskDetail>(`/api/v1/ops/tasks/${activeTask}`),
    enabled: !!activeTask,
    refetchInterval: 3000,
  });
  const events = useOpsEvents(activeTask);

  const createTask = async () => {
    setCreating(true);
    try {
      const r = await api<{ task_id: string }>("/api/v1/ops/tasks", {
        method: "POST",
        body: JSON.stringify(form),
      });
      setTaskId(r.task_id);
      setActiveTask(r.task_id);
    } finally {
      setCreating(false);
    }
  };

  const approve = async () => {
    if (!activeTask) return;
    await api(`/api/v1/ops/tasks/${activeTask}/approve`, {
      method: "POST",
      body: JSON.stringify({ approver: "demo", decision: "approved" }),
    });
  };

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card>
        <CardTitle>创建运维任务（Plan-Execute-Replan）</CardTitle>
        <div className="mb-3 rounded bg-blue-50 p-2 text-xs leading-relaxed text-blue-800">
          流程：提交告警 → Agent 生成计划并逐步执行（只读自动、写操作需审批）→ 证据驱动生成报告。
          勾选 dry_run 只展示拟执行动作（无需审批）；不勾选时写操作会弹出<b>审批按钮</b>，点击后任务继续。
        </div>
        <div className="space-y-2 text-sm">
          <label className="flex items-center gap-2">
            service
            <select className="flex-1 rounded border px-2 py-1" value={form.service} onChange={(e) => setForm({ ...form, service: e.target.value })}>
              <option value="payment-service">payment-service</option>
              <option value="order-service">order-service</option>
              <option value="inventory-service">inventory-service</option>
            </select>
          </label>
          <label className="flex items-center gap-2">
            alert_type
            <select className="flex-1 rounded border px-2 py-1" value={form.alert_type} onChange={(e) => setForm({ ...form, alert_type: e.target.value })}>
              <option value="high_error_rate">high_error_rate</option>
              <option value="sync_failure">sync_failure</option>
              <option value="downstream_timeout">downstream_timeout</option>
            </select>
          </label>
          <label className="flex items-center gap-2">
            dry_run
            <input type="checkbox" checked={form.dry_run} onChange={(e) => setForm({ ...form, dry_run: e.target.checked })} />
            <span className="text-xs text-slate-500">{form.dry_run ? "仅展示拟执行动作" : "写操作需审批（演示审批闭环）"}</span>
          </label>
          <Button onClick={createTask} disabled={creating} className="w-full">
            {creating ? "创建中…" : "创建任务"}
          </Button>
        </div>
        <div className="mt-3 flex items-center gap-2 text-sm">
          <input className="flex-1 rounded border px-2 py-1 font-mono text-xs" placeholder="task_id" value={taskId} onChange={(e) => setTaskId(e.target.value)} />
          <Button variant="outline" onClick={() => setActiveTask(taskId)}>加载</Button>
        </div>
        {task.data && (
          <div className="mt-2 text-sm">
            <Badge tone={statusTone(task.data.status)}>{task.data.status}</Badge>
            {task.data.dry_run && <Badge tone="blue">dry_run</Badge>}
            <div className="mt-1 text-xs text-slate-400">{task.data.service} / {task.data.alert_type} / trace: {task.data.trace_id}</div>
          </div>
        )}
      </Card>

      <div className="lg:col-span-2 space-y-4">
        <Card>
          <CardTitle>运维轨迹时间线（Planner → Execute → Evidence → Approval → Resume → Report）</CardTitle>
          {events.status === "error" && <p className="mb-2 text-sm text-amber-600">{events.error}</p>}
          {events.events.length === 0 ? (
            <div className="flex flex-col items-center gap-2 py-8 text-slate-400">
              <div className="text-3xl">🛠️</div>
              <p className="text-sm">左侧创建任务后，执行轨迹将实时展示在这里</p>
              <p className="text-xs">示例：payment-service / high_error_rate（含重规划演示）；不勾选 dry_run 演示审批闭环</p>
            </div>
          ) : (
            <Timeline events={events.events} status={task.data?.status} onApprove={approve} report={task.data?.report ?? null} />
          )}
        </Card>
      </div>
    </div>
  );
}

function Timeline({ events, status, onApprove, report }: { events: Array<{ id: number; event: string; data: Record<string, unknown> }>; status?: string; onApprove: () => void; report: OpsReport | null }) {
  const steps = new Map<string, { started: boolean; completed?: Record<string, unknown> }>();
  const nodes: Array<{ key: string; badge: string; tone: "blue" | "green" | "red" | "amber" | "gray"; text: string; approve?: boolean }> = [];

  for (const e of events) {
    const d = e.data as Record<string, any>;
    switch (e.event) {
      case "plan_created":
        nodes.push({ key: `plan-${e.id}`, badge: "plan_created", tone: "blue", text: `目标：${d.objective}（${d.step_count} 步）` });
        break;
      case "step_started":
        steps.set(String(d.step_id), { started: true });
        nodes.push({ key: `start-${e.id}`, badge: "step_started", tone: "blue", text: `执行 ${d.tool_name}` });
        break;
      case "step_completed":
        steps.set(String(d.step_id), { started: true, completed: d });
        nodes.push({ key: `done-${e.id}`, badge: `step_completed:${d.status}`, tone: statusTone(String(d.status)), text: `${d.tool_name ?? ""} ${d.evidence_summary ?? ""}`.trim() });
        break;
      case "replan":
        nodes.push({ key: `replan-${e.id}`, badge: "replan", tone: "amber", text: `重规划：${d.reason_code}` });
        break;
      case "approval_required":
        nodes.push({
          key: `approval-${e.id}`,
          badge: "approval_required",
          tone: "amber",
          text: `${d.action_summary}（风险：${d.risk_level}）`,
          approve: status === "waiting_approval",
        });
        break;
      case "report":
        nodes.push({ key: `report-${e.id}`, badge: "report", tone: "green", text: String(d.report_summary ?? "") });
        break;
      case "done":
        nodes.push({ key: `done-${e.id}`, badge: "done", tone: "green", text: String(d.resource_url ?? "") });
        break;
      case "message":
        if (d.event === "heartbeat") break;
        nodes.push({ key: `msg-${e.id}`, badge: String(d.event ?? "event"), tone: "gray", text: JSON.stringify(d).slice(0, 120) });
        break;
    }
  }

  return (
    <div>
      <ol className="space-y-2">
        {nodes.map((n) => (
          <li key={n.key} className="flex items-start gap-2 text-sm">
            <Badge tone={n.tone}>{n.badge}</Badge>
            <span className="flex-1">{n.text}</span>
            {n.approve && (
              <Button onClick={onApprove} variant="danger" className="text-xs">审批执行</Button>
            )}
          </li>
        ))}
      </ol>
      {report && <ReportCard report={report} />}
    </div>
  );
}

function ReportCard({ report }: { report: OpsReport }) {
  return (
    <div className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm">
      <div className="mb-1 font-semibold">结构化报告</div>
      <p><span className="text-slate-500">summary:</span> {report.summary}</p>
      <p><span className="text-slate-500">root_cause:</span> {report.root_cause ?? "—"}</p>
      <p><span className="text-slate-500">confidence:</span> {report.confidence}</p>
      <p className="mt-1 text-xs text-slate-500">evidence_ids: {report.evidence_ids.join(", ") || "—"}</p>
      <p className="text-xs text-slate-500">executed_steps: {report.executed_steps.map((s) => `${s.tool_name}(${s.status})`).join(" → ")}</p>
      <p className="text-xs text-slate-500">recommendations: {report.recommendations.join("；")}</p>
      <p className="text-xs text-slate-500">assumptions: {report.assumptions.join("；")}</p>
    </div>
  );
}
