import { Icon, IconName } from "@/components/icons";

/* ------------------------------------------------------------------------- */
/* Classes réutilisables (boutons, champs, tableaux)                          */
/* ------------------------------------------------------------------------- */

const BTN_BASE =
  "inline-flex items-center justify-center gap-2 h-10 px-4 rounded-btn text-label transition duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";

/** Bouton d'action principale (orange). */
export const btnCta = `${BTN_BASE} bg-cta text-on-cta hover:opacity-90`;
/** Bouton principal (bleu). */
export const btnPrimary = `${BTN_BASE} bg-primary text-on-primary hover:opacity-90`;
/** Bouton secondaire (contour). */
export const btnSecondary = `${BTN_BASE} border border-outline-variant bg-surface-lowest text-on-surface hover:bg-surface-container`;
/** Bouton d'action risquée (rouge doux). */
export const btnDanger = `${BTN_BASE} border border-danger/30 bg-danger-container text-on-danger-container hover:opacity-90`;
/** Lien texte. */
export const linkText = "text-label text-primary underline-offset-2 hover:underline";

export const inputClass =
  "w-full rounded-btn border border-outline-variant bg-surface-lowest px-3 py-2 text-body text-on-surface placeholder:text-on-surface-variant focus:outline-none focus:ring-2 focus:ring-primary";
export const selectClass =
  "h-10 rounded-btn border border-outline-variant bg-surface-lowest px-3 text-body text-on-surface focus:outline-none focus:ring-2 focus:ring-primary";
export const fieldLabel = "mb-1 block text-label-sm uppercase text-on-surface-variant";

export const tableWrap = "overflow-x-auto rounded-tile border border-outline-variant";
export const tableClass = "w-full border-collapse text-left";
export const theadClass = "border-b border-outline-variant bg-surface-low";
export const thClass = "whitespace-nowrap px-4 py-3 text-label-sm uppercase text-on-surface-variant";
export const tdClass = "px-4 py-3 text-body-sm text-on-surface";
export const trClass = "border-t border-outline-variant transition-colors hover:bg-surface-low";

/* ------------------------------------------------------------------------- */
/* Badges                                                                     */
/* ------------------------------------------------------------------------- */

export type Tone = "neutral" | "primary" | "success" | "warning" | "error" | "info" | "cta";

const TONES: Record<Tone, string> = {
  neutral: "border border-outline-variant bg-surface-container text-on-surface-variant",
  primary: "bg-primary-container text-primary",
  success: "bg-success-container text-on-success-container",
  warning: "bg-warning-container text-on-warning-container",
  error: "bg-danger-container text-on-danger-container",
  info: "bg-info-container text-on-info-container",
  cta: "bg-cta-soft text-on-cta-soft",
};

export function Badge({
  tone = "neutral",
  icon,
  children,
}: {
  tone?: Tone;
  icon?: IconName;
  children: React.ReactNode;
}) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-label-sm ${TONES[tone]}`}>
      {icon ? <Icon name={icon} className="h-4 w-4" /> : null}
      {children}
    </span>
  );
}

export function scoreTone(score: number): Tone {
  return score >= 80 ? "success" : score >= 60 ? "warning" : "error";
}

export function ScoreBadge({ score }: { score?: number | null }) {
  if (score == null) return <span className="text-on-surface-variant">—</span>;
  return (
    <span className="tabular-nums">
      <Badge tone={scoreTone(score)}>{score.toFixed(1)} / 100</Badge>
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: "error" | "to_verify" }) {
  if (severity === "error") return <Badge tone="error">Erreur certaine</Badge>;
  return <Badge tone="warning">À vérifier</Badge>;
}

export function Phase2Badge() {
  return <Badge tone="cta">Prévu en Phase 2</Badge>;
}

/* ------------------------------------------------------------------------- */
/* Cartes                                                                     */
/* ------------------------------------------------------------------------- */

export const cardClass =
  "rounded-card border border-outline-variant bg-surface-lowest p-6 shadow-sm";

export function StatCard({
  label,
  value,
  hint,
  icon,
  tone = "primary",
}: {
  label: string;
  value: string | number;
  hint?: string;
  icon?: IconName;
  tone?: Tone;
}) {
  return (
    <article className={`${cardClass} flex h-full flex-col justify-between gap-4`}>
      <header className="flex items-center justify-between gap-2">
        <h2 className="text-label-sm uppercase text-on-surface-variant">{label}</h2>
        {icon ? (
          <span className={`inline-flex h-9 w-9 items-center justify-center rounded-tile ${TONES[tone]}`}>
            <Icon name={icon} />
          </span>
        ) : null}
      </header>
      <div className="flex flex-col gap-1">
        <p className="text-display-sm tabular-nums text-primary md:text-display">{value}</p>
        {hint ? <p className="text-body-sm text-on-surface-variant">{hint}</p> : null}
      </div>
    </article>
  );
}

export function SectionCard({
  title,
  children,
  action,
  id,
  className = "",
}: {
  title: string;
  children: React.ReactNode;
  action?: React.ReactNode;
  id?: string;
  className?: string;
}) {
  return (
    <section id={id} className={`${cardClass} flex scroll-mt-24 flex-col gap-4 ${className}`}>
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-outline-variant pb-4">
        <h2 className="text-headline text-primary">{title}</h2>
        {action}
      </header>
      {children}
    </section>
  );
}

export function LoadingBlock({ label = "Chargement en cours…" }: { label?: string }) {
  return (
    <div className={`${cardClass} flex flex-col gap-4`} aria-busy="true">
      <div className="h-4 w-1/4 animate-pulse rounded-btn bg-surface-high" />
      <div className="space-y-3">
        <div className="h-10 w-full animate-pulse rounded-btn bg-surface-container" />
        <div className="h-10 w-full animate-pulse rounded-btn bg-surface-container" />
        <div className="h-10 w-full animate-pulse rounded-btn bg-surface-container" />
      </div>
      <p className="text-body-sm text-on-surface-variant">{label}</p>
    </div>
  );
}

export function Spinner() {
  return (
    <span className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-primary/25 border-t-primary" />
  );
}

export function ErrorBlock({ message }: { message: string }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-3 rounded-tile border border-danger/30 bg-danger-container px-4 py-3 text-body text-on-danger-container"
    >
      <Icon name="alert" className="mt-0.5 h-5 w-5" />
      <span>{message}</span>
    </div>
  );
}

export function SuccessBlock({ message }: { message: string }) {
  return (
    <div
      role="status"
      className="flex items-start gap-3 rounded-tile border border-success/30 bg-success-container px-4 py-3 text-body text-on-success-container"
    >
      <Icon name="checkCircle" className="mt-0.5 h-5 w-5" />
      <span>{message}</span>
    </div>
  );
}

export function InfoBlock({ children, tone = "primary" }: { children: React.ReactNode; tone?: "primary" | "cta" }) {
  const cls =
    tone === "cta"
      ? "border-cta/40 bg-cta-soft text-on-cta-soft"
      : "border-primary/15 bg-primary-container text-primary";
  return (
    <div className={`flex items-start gap-3 rounded-tile border px-4 py-3 text-body ${cls}`}>
      <Icon name="info" className="mt-0.5 h-5 w-5" />
      <div>{children}</div>
    </div>
  );
}

/** Jauge circulaire du score (0–100). */
/** `neutral` : score sans couleur de niveau (ex. structure du fichier à vérifier). */
export function ScoreGauge({ score, neutral = false }: { score: number; neutral?: boolean }) {
  const r = 68;
  const circumference = 2 * Math.PI * r;
  const pct = Math.max(0, Math.min(100, score)) / 100;
  const color = neutral
    ? "text-outline"
    : score >= 80
      ? "text-success"
      : score >= 60
        ? "text-warning"
        : "text-danger";
  return (
    <div className="relative flex h-44 w-44 items-center justify-center">
      <svg className="h-44 w-44 -rotate-90" viewBox="0 0 160 160" aria-hidden="true">
        <circle cx="80" cy="80" r={r} stroke="currentColor" strokeWidth="12" fill="none" className="text-surface-high" />
        <circle
          cx="80"
          cy="80"
          r={r}
          stroke="currentColor"
          strokeWidth="12"
          fill="none"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={circumference * (1 - pct)}
          className={`${color} transition-all`}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
        <span className="text-display-sm tabular-nums text-primary md:text-display">{score.toFixed(1)}</span>
        <span className="text-body-sm text-on-surface-variant">sur 100</span>
      </div>
    </div>
  );
}

/** Barre de progression d'une dimension du score. */
export function DimensionBar({
  label,
  value,
  max,
  note,
  hint,
}: {
  label: string;
  value: number;
  max: number;
  note?: string;
  /** Infobulle : ce qui a fait baisser la dimension. */
  hint?: string;
}) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0;
  const bar = pct >= 80 ? "bg-success" : pct >= 60 ? "bg-warning" : "bg-danger";
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-label text-on-surface">
          {label}
          {note ? <span className="ml-2 text-body-sm font-normal text-on-surface-variant">({note})</span> : null}
          {hint ? (
            <span
              tabIndex={0}
              title={hint}
              aria-label={hint}
              className="ml-2 inline-flex h-4 w-4 cursor-help items-center justify-center rounded-full border border-outline text-[10px] font-semibold text-on-surface-variant"
            >
              i
            </span>
          ) : null}
        </span>
        <span className="text-body-sm tabular-nums text-on-surface-variant">
          {value} / {max}
        </span>
      </div>
      <div className="h-2.5 w-full overflow-hidden rounded-full bg-surface-container">
        <div className={`h-full rounded-full ${bar}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

export function ScoreBar({ score }: { score: number }) {
  const width = Math.max(0, Math.min(100, score));
  const bar = score >= 80 ? "bg-success" : score >= 60 ? "bg-warning" : "bg-danger";
  return (
    <div>
      <div className="mb-2 flex items-end justify-between gap-3">
        <p className="text-display tabular-nums text-primary">{score.toFixed(1)}</p>
        <p className="pb-1 text-body-sm text-on-surface-variant">sur 100</p>
      </div>
      <div className="h-3 overflow-hidden rounded-full bg-surface-container">
        <div className={`h-full rounded-full transition-all ${bar}`} style={{ width: `${width}%` }} />
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------------- */
/* Utilitaires                                                                */
/* ------------------------------------------------------------------------- */

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} o`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} Ko`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} Mo`;
}

export function categoryLabel(category: string): string {
  const map: Record<string, string> = {
    missing: "Valeurs manquantes",
    duplicate: "Doublons",
    duplicate_id: "Identifiants dupliqués",
    invalid_domain: "Hors domaine (codes)",
    validity_summary: "Synthèse validité",
    incoherence: "Incohérence",
    coherence_summary: "Synthèse cohérence",
    rules_summary: "Règles manuel INSTAD",
    rule_violation: "Règles métier",
    profile_summary: "Synthèse profil de règles",
    outlier_iqr: "Atypique (IQR)",
    outlier_iforest: "Atypique (Isolation Forest)",
    outlier_summary: "Synthèse atypiques",
    html_tags: "Balises HTML",
    invalid_date: "Dates invalides",
    format_summary: "Synthèse formats",
    formula_mismatch: "Formule différente",
    formula_typed: "Nombre saisi parmi des formules",
    total_check: "Ligne TOTAL",
    summary_check: "Récapitulatif",
    excel_error: "Erreur Excel",
    excel_audit_summary: "Synthèse contrôles Excel",
    type_mismatch: "Texte à la place d’un nombre ou d’une date",
    format_minority: "Format différent",
    sign_unexpected: "Signe inattendu",
    duplicate_value: "Valeur en double",
    row_repeated: "Ligne répétée",
    spelling_variant: "Variante d’écriture",
    date_order: "Ordre des dates",
    date_far: "Date loin des autres",
    conditional_empty: "Vide conditionnel",
    isolated_row: "Ligne isolée",
    amount_order: "Ordre des montants",
    impossible_date: "Date impossible",
  };
  return map[category] ?? category;
}
