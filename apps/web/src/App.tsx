import { NavLink, Route, Routes } from "react-router-dom";
import { ChatPage } from "./features/chat/ChatPage";
import { KnowledgePage } from "./features/knowledge/KnowledgePage";
import { OpsPage } from "./features/ops/OpsPage";
import { cn } from "./lib/utils";

const tabs = [
  { to: "/chat", label: "智能对话" },
  { to: "/knowledge", label: "知识库" },
  { to: "/ops", label: "运维中心" },
];

export function App() {
  return (
    <div className="mx-auto max-w-5xl p-4">
      <header className="mb-4 flex items-center justify-between">
        <h1 className="text-xl font-bold">OnCall Agent</h1>
        <nav className="flex gap-1">
          {tabs.map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              className={({ isActive }) =>
                cn(
                  "rounded-md px-3 py-1.5 text-sm font-medium",
                  isActive ? "bg-blue-600 text-white" : "text-slate-600 hover:bg-slate-200",
                )
              }
            >
              {t.label}
            </NavLink>
          ))}
        </nav>
      </header>
      <Routes>
        <Route path="/chat" element={<ChatPage />} />
        <Route path="/knowledge" element={<KnowledgePage />} />
        <Route path="/ops" element={<OpsPage />} />
        <Route path="*" element={<ChatPage />} />
      </Routes>
    </div>
  );
}
