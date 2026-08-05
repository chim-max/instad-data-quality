import { AppShell } from "@/components/AppShell";

export default function ValidationPage() {
  return (
    <AppShell
      title="Validation des corrections"
      subtitle="Prévu en Phase 2 — aucune correction n'est appliquée sans validation humaine."
    >
      <div className="rounded-lg border border-[var(--instad-border)] bg-white p-6 text-sm text-[var(--instad-slate)] shadow-sm">
        <p>
          Cet écran accueillera la file de propositions (corriger / ignorer / vérifier) et
          enregistrera chaque décision humaine dans SQLite pour traçabilité.
        </p>
        <p className="mt-3 text-[var(--instad-muted)]">
          Phase 1 : détection et scoring uniquement. Les stubs backend{" "}
          <code>CorrectionService</code> et le modèle <code>Decision</code> sont déjà en place.
        </p>
      </div>
    </AppShell>
  );
}
