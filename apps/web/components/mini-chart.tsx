"use client";

import { Line, LineChart, ResponsiveContainer, Tooltip } from "recharts";

export function MiniChart({ data }: { data: Array<{ time: string; close: number }> }) {
  return (
    <div className="h-20 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data}>
          <Tooltip
            contentStyle={{ background: "#121926", border: "1px solid #263349", borderRadius: 16 }}
            labelStyle={{ color: "#cbd5e1" }}
          />
          <Line type="monotone" dataKey="close" stroke="#7DD3FC" strokeWidth={2} dot={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
