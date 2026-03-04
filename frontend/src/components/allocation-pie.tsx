"use client";

import { PieChart, Pie, Cell, ResponsiveContainer, Tooltip } from "recharts";
import type { Allocation } from "@/lib/api";

const COLORS = [
  "#6366f1", // indigo
  "#8b5cf6", // violet
  "#a78bfa", // purple
  "#c084fc", // fuchsia
  "#e879f9", // pink
  "#f472b6", // rose
  "#fb923c", // orange
  "#facc15", // yellow
];

interface AllocationPieProps {
  allocations: Allocation[];
  size?: number;
}

export function AllocationPie({ allocations, size = 200 }: AllocationPieProps) {
  if (!allocations.length) return null;

  const data = allocations.map((a) => ({
    name: a.vault_name.length > 20 ? a.vault_name.slice(0, 20) + "..." : a.vault_name,
    value: Number((a.allocation_pct * 100).toFixed(1)),
    chain: a.chain,
    protocol: a.protocol,
    apy: a.apy,
  }));

  return (
    <div className="flex items-center gap-4">
      <ResponsiveContainer width={size} height={size}>
        <PieChart>
          <Pie
            data={data}
            cx="50%"
            cy="50%"
            innerRadius={size * 0.3}
            outerRadius={size * 0.44}
            paddingAngle={2}
            dataKey="value"
            strokeWidth={0}
          >
            {data.map((_, index) => (
              <Cell key={index} fill={COLORS[index % COLORS.length]} />
            ))}
          </Pie>
          <Tooltip
            contentStyle={{
              backgroundColor: "#18181b",
              border: "1px solid #27272a",
              borderRadius: "8px",
              fontSize: 12,
            }}
            formatter={(value) => [`${value}%`, "Allocation"]}
          />
        </PieChart>
      </ResponsiveContainer>

      {/* Legend */}
      <div className="space-y-1.5 flex-1">
        {data.map((item, i) => (
          <div key={i} className="flex items-center gap-2">
            <div
              className="w-2.5 h-2.5 rounded-sm flex-shrink-0"
              style={{ backgroundColor: COLORS[i % COLORS.length] }}
            />
            <span className="text-xs text-zinc-400 truncate flex-1">
              {item.name}
            </span>
            <span className="text-xs text-zinc-500 font-mono">
              {item.value}%
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
