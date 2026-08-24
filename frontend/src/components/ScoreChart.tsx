"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ScoreBreakdown } from "@/lib/api";

export function ScoreChart({ score }: { score: ScoreBreakdown }) {
  const validityActive = score.notes?.validity_status === "active";
  const data = [
    { name: "Complétude", value: score.completeness, max: score.weights.completeness },
    { name: "Unicité", value: score.uniqueness, max: score.weights.uniqueness },
    {
      name: validityActive ? "Validité" : "Validité*",
      value: score.validity,
      max: score.weights.validity,
    },
    { name: "Cohérence*", value: score.coherence, max: score.weights.coherence },
    { name: "Atypiques*", value: score.outliers, max: score.weights.outliers },
  ];

  return (
    <div className="h-72 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 8 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#dbe3f0" />
          <XAxis dataKey="name" tick={{ fontSize: 12 }} />
          <YAxis domain={[0, 30]} tick={{ fontSize: 12 }} />
          <Tooltip
            formatter={(value, _name, item) => {
              const max = (item?.payload as { max?: number } | undefined)?.max ?? "";
              return [`${value ?? 0} / ${max}`, "Points"];
            }}
          />
          <Bar dataKey="value" fill="#0b3d91" radius={[4, 4, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
      <p className="mt-2 text-xs text-[var(--instad-muted)]">
        {validityActive
          ? "* Cohérence et atypiques encore réservés. Validité active sur dictionnaire SPSS."
          : "* Validité / cohérence / atypiques réservés tant qu’aucun dictionnaire codé n’est disponible."}
      </p>
    </div>
  );
}
