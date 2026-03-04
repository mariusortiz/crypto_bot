"use client";

import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";

interface DataPoint {
  timestamp: string;
  apy_total: number;
  apy_base: number;
  tvl_usd: number;
}

interface APYChartProps {
  data: DataPoint[];
  height?: number;
}

function formatDate(ts: string) {
  const d = new Date(ts);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

function formatAPY(val: number) {
  return `${val.toFixed(1)}%`;
}

export function APYChart({ data, height = 240 }: APYChartProps) {
  if (!data.length) {
    return (
      <div
        className="flex items-center justify-center text-zinc-600 text-sm"
        style={{ height }}
      >
        No historical data
      </div>
    );
  }

  const chartData = data.map((d) => ({
    date: formatDate(d.timestamp),
    total: Number(d.apy_total.toFixed(2)),
    base: Number(d.apy_base.toFixed(2)),
  }));

  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={chartData} margin={{ top: 5, right: 10, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id="apyGradient" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#6366f1" stopOpacity={0.3} />
            <stop offset="95%" stopColor="#6366f1" stopOpacity={0} />
          </linearGradient>
          <linearGradient id="baseGradient" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#22c55e" stopOpacity={0.2} />
            <stop offset="95%" stopColor="#22c55e" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
        <XAxis
          dataKey="date"
          stroke="#52525b"
          tick={{ fontSize: 11, fill: "#71717a" }}
          tickLine={false}
        />
        <YAxis
          stroke="#52525b"
          tick={{ fontSize: 11, fill: "#71717a" }}
          tickFormatter={formatAPY}
          tickLine={false}
          width={50}
        />
        <Tooltip
          contentStyle={{
            backgroundColor: "#18181b",
            border: "1px solid #27272a",
            borderRadius: "8px",
            fontSize: 12,
          }}
          labelStyle={{ color: "#a1a1aa" }}
          itemStyle={{ color: "#e4e4e7" }}
          formatter={(value) => [`${(value as number).toFixed(2)}%`]}
        />
        <Area
          type="monotone"
          dataKey="total"
          stroke="#6366f1"
          strokeWidth={2}
          fill="url(#apyGradient)"
          name="Total APY"
        />
        <Area
          type="monotone"
          dataKey="base"
          stroke="#22c55e"
          strokeWidth={1.5}
          fill="url(#baseGradient)"
          name="Base APY"
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}
