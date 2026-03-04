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
  tvl_usd: number;
}

interface TVLChartProps {
  data: DataPoint[];
  height?: number;
}

function formatDate(ts: string) {
  const d = new Date(ts);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

function formatTVL(val: number) {
  if (val >= 1e9) return `$${(val / 1e9).toFixed(1)}B`;
  if (val >= 1e6) return `$${(val / 1e6).toFixed(1)}M`;
  if (val >= 1e3) return `$${(val / 1e3).toFixed(0)}K`;
  return `$${val.toFixed(0)}`;
}

export function TVLChart({ data, height = 200 }: TVLChartProps) {
  if (!data.length) {
    return (
      <div
        className="flex items-center justify-center text-zinc-600 text-sm"
        style={{ height }}
      >
        No TVL data
      </div>
    );
  }

  const chartData = data.map((d) => ({
    date: formatDate(d.timestamp),
    tvl: Number(d.tvl_usd.toFixed(0)),
  }));

  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={chartData} margin={{ top: 5, right: 10, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id="tvlGradient" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#8b5cf6" stopOpacity={0.3} />
            <stop offset="95%" stopColor="#8b5cf6" stopOpacity={0} />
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
          tickFormatter={formatTVL}
          tickLine={false}
          width={60}
        />
        <Tooltip
          contentStyle={{
            backgroundColor: "#18181b",
            border: "1px solid #27272a",
            borderRadius: "8px",
            fontSize: 12,
          }}
          labelStyle={{ color: "#a1a1aa" }}
          formatter={(value) => [formatTVL(value as number), "TVL"]}
        />
        <Area
          type="monotone"
          dataKey="tvl"
          stroke="#8b5cf6"
          strokeWidth={2}
          fill="url(#tvlGradient)"
          name="TVL"
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}
