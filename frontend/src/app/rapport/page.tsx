import { AppShell } from "@/components/AppShell";

export default function RapportPage() {
  return (
    <AppShell
      title="Rapport final"
      subtitle="Prévu en Phase 2 — export du rapport d'analyse (JSON puis PDF)."
    >
      <div className="rounded-lg border border-[var(--instad-border)] bg-white p-6 text-sm text-[var(--instad-slate)] shadow-sm">
        <p>
          Le service <code>ReportService</code> est réservé. En Phase 1, consultez le détail d&apos;une
          analyse (score, profil, anomalies) depuis le tableau de bord ou l&apos;historique.
        </p>
      </div>
    </AppShell>
  );
}
