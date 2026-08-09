import { AppShell } from "@/components/AppShell";
import { Phase2Badge } from "@/components/ui";

export default function ValidationPage() {
  return (
    <AppShell
      title="Validation des corrections"
      subtitle="Cette page n’est pas encore opérationnelle."
    >
      <div className="rounded-lg border border-dashed border-[var(--instad-orange)] bg-white p-6 shadow-sm">
        <div className="mb-3">
          <Phase2Badge />
        </div>
        <p className="text-sm text-[var(--instad-slate)]">
          En Phase 2, un agent pourra examiner chaque proposition (corriger, ignorer ou vérifier) avant
          toute modification. Aucune correction n’est appliquée automatiquement dans ce prototype.
        </p>
      </div>
    </AppShell>
  );
}
