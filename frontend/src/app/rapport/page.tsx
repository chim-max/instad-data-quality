import { AppShell } from "@/components/AppShell";
import { Phase2Badge } from "@/components/ui";

export default function RapportPage() {
  return (
    <AppShell title="Rapport final" subtitle="Cette page n’est pas encore opérationnelle.">
      <div className="rounded-lg border border-dashed border-[var(--instad-orange)] bg-white p-6 shadow-sm">
        <div className="mb-3">
          <Phase2Badge />
        </div>
        <p className="text-sm text-[var(--instad-slate)]">
          L’export du rapport d’analyse (puis PDF) est prévu en Phase 2. Pour la démonstration actuelle,
          utilisez la page de résultats d’une analyse (score, intégrité, anomalies).
        </p>
      </div>
    </AppShell>
  );
}
