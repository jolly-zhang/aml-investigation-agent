import type { Alert } from "../lib/types";

const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

function statusClass(status: string): string {
  if (status === "已完成") {
    return "bg-emerald-50 text-emerald-700";
  }
  if (status === "调查中") {
    return "bg-blue-50 text-blue-700";
  }
  if (status === "失败") {
    return "bg-red-50 text-red-700";
  }
  if (status === "未完成") {
    return "bg-amber-50 text-amber-800";
  }
  return "bg-slate-100 text-slate-600";
}

export function AlertQueue({
  alerts,
  selectedId,
  busyId,
  decisions,
  onSelect,
}: {
  alerts: Alert[];
  selectedId: string | null;
  busyId: string | null;
  decisions: Record<string, "escalate" | "close">;
  onSelect: (alertId: string) => void;
}) {
  return (
    <section className="flex min-h-0 flex-col overflow-auto border-r border-slate-200 bg-slate-50">
      <h2 className="px-4 pb-2 pt-4 text-xs font-semibold tracking-wide text-slate-500">预警队列</h2>
      <div className="flex flex-col gap-2 px-3 pb-4">
        {alerts.map((alert) => {
          const busy = alert.alert_id === busyId;
          const status = busy ? "调查中" : alert.status;
          const escalate = decisions[alert.alert_id] === "escalate";
          const selected = alert.alert_id === selectedId;
          return (
            <button
              key={alert.alert_id}
              type="button"
              disabled={busy}
              onClick={() => onSelect(alert.alert_id)}
              className={[
                "rounded-xl border border-slate-200 bg-white px-3 py-3 text-left shadow-sm transition",
                selected ? "ring-2 ring-blue-500" : "",
                busy ? "cursor-wait" : "hover:shadow",
              ].join(" ")}
            >
              <strong className="block text-sm text-slate-900">{alert.customer_name}</strong>
              <div className="mt-0.5 text-xs text-slate-500">{alert.alert_id}</div>
              <div className="mt-1 text-sm tabular-nums text-slate-800">
                {money.format(Number(alert.amount))} {alert.currency}
              </div>
              <div className="mt-0.5 text-xs text-slate-500">{alert.rule}</div>
              <span className="mt-2 inline-flex flex-wrap items-center gap-1.5">
                <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs ${statusClass(status)}`}>
                  {busy ? (
                    <span className="h-3 w-3 animate-spin rounded-full border-2 border-blue-200 border-t-blue-600" />
                  ) : null}
                  {status}
                </span>
                {decisions[alert.alert_id] ? (
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs ${
                      escalate ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-700"
                    }`}
                  >
                    {escalate ? "建议升级" : "建议关闭"}
                  </span>
                ) : null}
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
