/** Argumentation personnalisée par anomalie (pas seulement par type). */

import type { Anomaly } from "@/lib/api";

export type AnomalyBrief = {
  pourquoi: string;
  methode: string;
  impact: string;
  action: string;
};

function col(a: Anomaly): string {
  return a.column_name ? `« ${a.column_name} »` : "le fichier";
}

function ligne(a: Anomaly): string {
  return a.row_index != null ? `ligne ${a.row_index + 1}` : "plusieurs lignes";
}

function valeur(a: Anomaly): string {
  if (a.current_value == null || a.current_value === "") return "valeur absente / vide";
  const v = String(a.current_value);
  return v.length > 80 ? `${v.slice(0, 77)}…` : v;
}

function num(extra: Record<string, unknown>, key: string): number | null {
  const v = extra[key];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function strList(extra: Record<string, unknown>, key: string, max = 8): string {
  const v = extra[key];
  if (!Array.isArray(v) || v.length === 0) return "";
  const items = v.slice(0, max).map(String);
  return items.join(", ") + (v.length > max ? ", …" : "");
}

export function explainAnomaly(a: Anomaly): AnomalyBrief {
  const extra = (a.extra || {}) as Record<string, unknown>;
  const c = col(a);
  const L = ligne(a);
  const val = valeur(a);

  // Profil de règles métier (ex. journaux de sécurité) : explication tirée de la règle elle-même.
  if (a.method?.startsWith("profil_") && a.category !== "profile_summary") {
    const profil = extra.profile_label ? String(extra.profile_label) : "de règles";
    const regle = extra.rule_label ? String(extra.rule_label) : "règle du profil";
    const message = extra.rule_message ? String(extra.rule_message) : a.explanation;
    const n = num(extra, "invalid_count");
    const format = a.category === "invalid_domain";
    return {
      pourquoi:
        a.row_index != null
          ? `À la ${L}, ${c} vaut « ${val} ». ${message}`
          : `${n ?? "Plusieurs"} ligne(s) enfreignent la règle « ${regle} ». ${message}`,
      methode: `Profil « ${profil} » — ${regle}.${a.row_index != null ? ` ${a.explanation}` : ""}`,
      impact: format
        ? `Les filtres, regroupements et jointures sur ${c} écarteront ou rattacheront mal ces lignes.`
        : `Les indicateurs calculés sur ces lignes (délais, gravité, volumes, alertes) seront faussés.`,
      action: format
        ? `Corriger ${c} au format attendu d’après la source, ou vider la cellule si la valeur est inconnue.`
        : `Vérifier la ligne dans la source (SIEM, pare-feu, annuaire) puis corriger la valeur en cause ou confirmer l’exception.`,
    };
  }

  // Contrôles Excel : textes en français courant fournis par le serveur, numérotation Excel uniquement.
  if (typeof extra.check === "string" && extra.check) {
    return {
      pourquoi: a.explanation,
      methode: extra.check,
      impact: typeof extra.impact === "string" && extra.impact ? extra.impact : a.explanation,
      action: typeof extra.action === "string" && extra.action ? extra.action : "Vérifier la cellule dans le fichier Excel.",
    };
  }

  switch (a.category) {
    case "missing": {
      const n = num(extra, "null_count");
      if (a.row_index != null) {
        return {
          pourquoi: `Sur ${L}, la variable ${c} n’a aucune valeur renseignée (${val}). Sans cette information, on ne peut pas produire un indicateur fiable pour cet enregistrement.`,
          methode: `Contrôle cellule par cellule : détection d’une cellule vide (NaN/null) dans ${c} à la ${L}.`,
          impact: `Cet enregistrement sera exclu ou mal compté dans tout calcul portant sur ${c} (taux, moyennes, tableaux croisés).`,
          action:
            typeof extra.suggested === "string"
              ? `Valeur proposée : « ${extra.suggested} »${
                  extra.suggestion_note ? ` (${String(extra.suggestion_note)})` : ""
                }, pré-remplie dans la cellule — à vérifier : l’accepter, la remplacer, ou rejeter.`
              : `Vérifier la source pour ${L} / ${c}. Si la non-réponse est légitime, documenter ; sinon saisir la valeur manquante après validation humaine.`,
        };
      }
      return {
        pourquoi: `La variable ${c} est incomplète${
          n != null ? ` : ${n} cellule(s) vide(s)` : ""
        }. Un champ massivement manquant dégrade la qualité globale du fichier de collecte.`,
        methode: `Comptage des valeurs manquantes sur toute la colonne ${c} (méthode null_count).`,
        impact: n != null
          ? `Environ ${n} enregistrement(s) concernés : les statistiques sur ${c} sous-représentent la réalité.`
          : `Les indicateurs basés sur ${c} seront biaisés.`,
        action: `Prioriser le contrôle de ${c} (recontact, correction saisie, ou documentation des manquants définis).`,
      };
    }

    case "duplicate": {
      const g = num(extra, "group_size");
      const total = num(extra, "duplicate_row_count");
      if (a.row_index != null) {
        return {
          pourquoi: `La ${L} est une copie exacte d’au moins une autre ligne${
            g != null ? ` (groupe de ${g} lignes identiques)` : ""
          }. Conserver les deux ferait compter deux fois le même cas.`,
          methode: `Comparaison exacte de toutes les colonnes (exact_row_duplicate) — la ${L} appartient à un groupe de doublons.`,
          impact: `Surestimation possible des effectifs si la ${L} reste dans les totaux sans arbitrage.`,
          action: `Comparer les lignes du groupe, garder une occurrence, archiver l’autre — décision humaine obligatoire (original intact).`,
        };
      }
      return {
        pourquoi: `${total ?? "Plusieurs"} ligne(s) sont entièrement identiques. Les doublons exacts gonflent artificiellement les totaux de l’enquête.`,
        methode: `Regroupement des lignes strictement égales sur toutes les colonnes.`,
        impact: `Les indicateurs d’effectif (ménages, individus, événements) peuvent être surestimés.`,
        action: `Examiner chaque groupe de doublons et ne conserver qu’une ligne après validation.`,
      };
    }

    case "duplicate_id": {
      const distinct = num(extra, "distinct_duplicated_ids");
      return {
        pourquoi: `La colonne identifiant ${c} contient des valeurs répétées${
          distinct != null ? ` (${distinct} identifiant(s) distincts concernés)` : ""
        }. Un même ID ne devrait en principe désigner qu’un seul enregistrement.`,
        methode: `Détection des valeurs non uniques dans ${c} (hors cellules vides).`,
        impact: `Fusion / jointure avec d’autres fichiers et suivi longitudinal deviennent ambigus.`,
        action: `Retracer la collecte pour chaque ID répété dans ${c} ; corriger ou fusionner après validation.`,
      };
    }

    case "invalid_domain": {
      const n = num(extra, "invalid_count");
      const allowed = strList(extra, "allowed_codes", 10);
      const examples = strList(extra, "examples", 5);
      if (a.row_index != null) {
        return {
          pourquoi: `À la ${L}, ${c} vaut « ${val} », code absent du dictionnaire SPSS. Ce code n’a pas de libellé autorisé pour cette variable.`,
          methode: `Comparaison de la valeur observée au jeu de codes du dictionnaire SPSS (libellés de valeurs${
            allowed ? ` ; codes connus : ${allowed}` : ""
          }).`,
          impact: `Les tris par modalité sur ${c} classeront mal cet enregistrement (libellé manquant / « autre » parasite).`,
          action: `Recoder « ${val} » vers un code valide du manuel, ou faire valider un nouveau code par INSTAD.`,
        };
      }
      return {
        pourquoi: `Sur ${c}, ${n ?? "plusieurs"} valeur(s) sortent du domaine codé SPSS${
          examples ? ` (ex. ${examples})` : ""
        }.`,
        methode: `Contrôle domaine vs dictionnaire embarqué du .sav${
          allowed ? ` — codes autorisés (extrait) : ${allowed}` : ""
        }.`,
        impact: `Les analyses catégorielles sur ${c} deviennent incohérentes (modalités non prévues).`,
        action: `Revoir les codes hors liste sur ${c} et les aligner sur le questionnaire / manuel.`,
      };
    }

    case "incoherence": {
      const n = num(extra, "invalid_count");
      const lo = extra.min;
      const hi = extra.max;
      const ruleId = extra.rule_id ? String(extra.rule_id) : null;
      if (a.method === "age_range") {
        return {
          pourquoi:
            a.row_index != null
              ? `À la ${L}, ${c} = « ${val} » est hors intervalle plausible d’âge (0–120). Une telle valeur est presque toujours une erreur de saisie ou un code manquant mal traité.`
              : `La variable ${c} contient ${n ?? "des"} âge(s) impossible(s) hors 0–120.`,
          methode: `Règle de borne d’âge appliquée à ${c} (min 0, max 120).`,
          impact: `Moyenne d’âge, pyramides et indicateurs démographiques sur ${c} sont faussés.`,
          action:
            a.row_index != null
              ? `Corriger la valeur « ${val} » à la ${L} après relecture du questionnaire.`
              : `Auditer les lignes signalées sur ${c} et corriger les âges impossibles.`,
        };
      }
      if (a.method === "student_age_cross") {
        return {
          pourquoi: `Incohérence inter-colonnes : statut « étudiant » incompatible avec un âge élevé (règle > 35). ${
            n != null ? `${n} ligne(s) concernées.` : ""
          }`,
          methode: `Croisement statut × âge (student_age_cross).`,
          impact: `Les effectifs d’étudiants / actifs par âge deviennent non fiables.`,
          action: `Vérifier le couple statut/âge sur chaque ligne signalée ; corriger l’une des deux variables.`,
        };
      }
      if (a.method === "yaml_bornes" || lo != null || hi != null) {
        return {
          pourquoi: `La valeur${a.row_index != null ? ` « ${val} »` : ""} sur ${c} viole la borne métier INSTAD [${
            lo ?? "−∞"
          } ; ${hi ?? "+∞"}]${n != null ? ` (${n} cas)` : ""}.`,
          methode: `Règle YAML de borne sur ${c}${ruleId ? ` (règle ${ruleId})` : ""}.`,
          impact: `Non-conformité au manuel de collecte pour ${c}.`,
          action: `Aligner ${c} sur les bornes du manuel après validation humaine.`,
        };
      }
      return {
        pourquoi:
          a.row_index != null
            ? `À la ${L}, ${c} = « ${val} » entre en contradiction avec une règle de cohérence métier.`
            : `Règle de cohérence enfreinte sur ${c}${n != null ? ` (${n} ligne(s))` : ""}.`,
        methode: a.method
          ? `Méthode ${a.method} appliquée à ${c}.`
          : `Contrôle de cohérence sur ${c}.`,
        impact: `Les croisements impliquant ${c} ne sont plus fiables pour l’aide à la décision.`,
        action: `Revoir ${c}${a.row_index != null ? ` à la ${L}` : ""} et corriger la valeur incohérente.`,
      };
    }

    // Textes sans jargon : seuils, multiples d'IQR, z robuste et scores sont dans « Détails techniques ».
    case "outlier_iqr": {
      if (a.row_index != null) {
        return {
          pourquoi: `À la ${L}, ${c} = « ${val} » est très éloignée des autres valeurs de la colonne. Ce n’est pas forcément une erreur : un cas réel rare est possible, mais une faute de frappe (zéro en trop, mauvaise unité) aussi.`,
          methode: `On regarde entre quelles valeurs se trouvent la plupart des données de ${c}, puis on signale celles qui en sont très loin (méthode IQR).`,
          impact: `Si elle est fausse, cette seule valeur peut fausser la moyenne ou le total de ${c}.`,
          action: `Vérifier « ${val} » auprès de la source, puis corriger, ou conserver avec une justification.`,
        };
      }
      return {
        pourquoi: `Certaines valeurs de ${c} sont très éloignées des autres. Elles sont signalées pour être vérifiées, pas condamnées.`,
        methode: `On regarde entre quelles valeurs se trouvent la plupart des données de ${c}, puis on signale celles qui en sont très loin (méthode IQR).`,
        impact: `Les moyennes et totaux de ${c} sont sensibles à ces valeurs extrêmes.`,
        action: `Passer en revue les lignes signalées pour ${c} et décider au cas par cas.`,
      };
    }

    case "outlier_iforest": {
      const names = driverColumns(extra);
      if (a.row_index != null) {
        return {
          pourquoi: `Prise colonne par colonne, chaque valeur de la ${L} peut sembler normale, mais leur combinaison ne ressemble presque à aucune autre ligne.`,
          methode: `Un modèle compare chaque ligne à toutes les autres en regardant plusieurs colonnes à la fois (méthode Isolation Forest)${
            names.length ? ` ; ici, l’écart vient surtout de ${names.slice(0, 3).join(", ")}` : ""
          }.`,
          impact: `Ligne possiblement erronée pour les analyses croisées, ou profil rare mais légitime.`,
          action: `Ne pas corriger sur ce seul signal : ouvrir la ${L}, contrôler les colonnes citées, puis décider.`,
        };
      }
      return {
        pourquoi: `${num(extra, "invalid_count") ?? "Des"} ligne(s) ressemblent très peu aux autres quand on regarde plusieurs colonnes ensemble.`,
        methode: `Un modèle compare chaque ligne à toutes les autres en regardant plusieurs colonnes à la fois (méthode Isolation Forest).`,
        impact: `Aide à repérer des lignes « étranges » sans règle écrite ; certaines peuvent être des cas réels rares.`,
        action: `Traiter chaque ligne listée « à vérifier », avec un agent humain.`,
      };
    }

    case "html_tags": {
      const suggested = extra.suggested != null ? String(extra.suggested) : null;
      return {
        pourquoi: `À la ${L}, ${c} contient du code HTML (« ${val} ») : reste d’une saisie web ou d’un copier-coller, pas une réponse de l’enquêté.`,
        methode: `Recherche de balises (<b>, </p>, <br/>…) et d’entités (&amp;, &#39;…) par expression régulière dans les cellules de texte.`,
        impact: `Les balises faussent les comptages de modalités et s’affichent telles quelles dans les tableaux publiés.`,
        action: suggested
          ? `Remplacer par le texte nettoyé « ${suggested} » (proposé dans la cellule), ou rejeter si le HTML est voulu.`
          : `Retirer les balises de ${c} à la ${L}.`,
      };
    }

    case "invalid_date": {
      const problem = extra.problem ? String(extra.problem) : "invalide";
      const suggested = typeof extra.suggested === "string" ? extra.suggested : null;
      const note = extra.suggestion_note ? ` (${String(extra.suggestion_note)})` : "";
      return {
        pourquoi: `À la ${L}, ${c} vaut « ${val} » : date ${problem}.`,
        methode: `Lecture de la date (format AAAA-MM-JJ puis JJ/MM/AAAA) ; refus des dates impossibles (31/02), antérieures à 1900 ou postérieures à aujourd’hui.`,
        impact: `Âges, durées et périodes de collecte calculés à partir de ${c} seront faux pour cet enregistrement.`,
        action: suggested
          ? `Date proposée : ${suggested}${note}, pré-remplie dans la cellule — à vérifier : l’accepter, la remplacer, ou rejeter.`
          : `Saisir la date correcte d’après le questionnaire, ou rejeter si la valeur est vérifiée.`,
      };
    }

    case "format_summary":
    case "validity_summary":
    case "coherence_summary":
    case "outlier_summary":
    case "rules_summary": {
      const checked = num(extra, "checked_cells");
      const invalid = num(extra, "invalid_cells");
      const findings = num(extra, "findings") ?? num(extra, "incoherence_count");
      return {
        pourquoi: `Synthèse du contrôle « ${a.category.replace("_summary", "")} » pour prioriser le travail d’appurement sur ce fichier.`,
        methode: a.explanation,
        impact:
          invalid != null && checked != null
            ? `${invalid}/${checked} cellule(s) hors norme sur ce contrôle.`
            : findings != null
              ? `${findings} signalement(s) liés à cette synthèse.`
              : "Vue d’ensemble pour le score et le tableau de bord.",
        action: `Filtrer la liste sur la catégorie détaillée correspondante, puis traiter cas par cas.`,
      };
    }

    default:
      return {
        pourquoi: a.explanation,
        methode: a.method ? `Méthode technique : ${a.method}` : "Détection automatique",
        impact:
          a.severity === "error"
            ? `Signalement certain sur ${c}${a.row_index != null ? ` (${L})` : ""}.`
            : `Hypothèse à confirmer sur ${c}${a.row_index != null ? ` (${L})` : ""}.`,
        action:
          a.proposed_action === "correct"
            ? `Corriger ${c}${a.row_index != null ? ` à la ${L}` : ""} après validation.`
            : `Vérifier ${c}${a.row_index != null ? ` (${L}, valeur « ${val} »)` : ""} avant action.`,
      };
  }
}

export function actionLabel(action: string): string {
  if (action === "correct") return "Corriger (après validation)";
  if (action === "ignore") return "Ignorer (si justifié)";
  return "Vérifier";
}

/* ------------------------------------------------------------------------- */
/* Atypiques (IQR, Isolation Forest) : texte court en français courant        */
/* ------------------------------------------------------------------------- */

/** Contrôles de domaine : s'ils signalent aussi la cellule, l'atypique est « probablement une erreur ». */
const DOMAIN_CATEGORIES: ReadonlySet<string> = new Set(["invalid_domain"]);

type Driver = { column?: string; value?: number; typical?: number; robust_z?: number; contribution_pct?: number; direction?: string };

function drivers(extra: Record<string, unknown>): Driver[] {
  return Array.isArray(extra.drivers) ? (extra.drivers as Driver[]).filter((d) => d && d.column) : [];
}

/** Colonnes qui expliquent le plus l'écart d'une ligne Isolation Forest (ordre du backend). */
function driverColumns(extra: Record<string, unknown>): string[] {
  return drivers(extra).map((d) => String(d.column));
}

/** Nombre lisible en français : 24 838 ; 4,5 ; 0,35. */
export function formatNumber(v: number): string {
  const digits = Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 1 ? 1 : 2;
  return v.toLocaleString("fr-FR", { maximumFractionDigits: digits });
}

function cellValue(a: Anomaly): string {
  const raw = a.current_value;
  if (raw == null || raw === "") return "(vide)";
  const n = Number(raw);
  return Number.isFinite(n) && String(raw).trim() !== "" ? formatNumber(n) : String(raw);
}

/**
 * « La plupart sont entre A et B » : bornes de la zone habituelle, ramenées aux valeurs
 * réellement observées. Pas de borne basse négative quand la colonne est positive
 * (ports, comptages, montants) : elle est alors remplacée par 0.
 */
function usualRange(extra: Record<string, unknown>, columnCard?: Anomaly, domain?: DomainBounds): string | null {
  const low = num(extra, "low");
  const high = num(extra, "high");
  if (low == null || high == null) return null;
  const cardExtra = (columnCard?.extra ?? extra) as Record<string, unknown>;
  const profile = (cardExtra.profile ?? {}) as Record<string, unknown>;
  const min = num(profile, "min");
  const max = num(profile, "max");
  const q1 = num(cardExtra, "q1") ?? num(profile, "q1");
  let from: number | null = min != null ? Math.max(low, min) : low;
  let to = max != null ? Math.min(high, max) : high;
  // Domaine connu (profil de règles) : jamais « entre 0 et 14 » pour un score ≤ 10.
  if (domain?.max != null) to = Math.min(to, domain.max);
  if (domain?.min != null) from = Math.max(from, domain.min);
  if (from > to) from = to;
  if (from < 0 && (q1 == null || q1 >= 0)) from = q1 == null ? null : 0;
  return from == null
    ? `la plupart ne dépassent pas ${formatNumber(to)}`
    : `la plupart sont entre ${formatNumber(from)} et ${formatNumber(to)}`;
}

/** Contexte utile au texte : autres anomalies de l'analyse (carte « colonne », contrôles de domaine). */
export type OutlierContext = {
  /** Carte « colonne entière » IQR par colonne. */
  iqrCards: Map<string, Anomaly>;
  /** Cellules « ligne|colonne » signalées par un contrôle de domaine. */
  domainCells: Set<string>;
  /** Bornes du domaine par colonne (contrôles de format du profil : port ≤ 65535, CVSS ≤ 10…). */
  domainBounds: Map<string, DomainBounds>;
};

export type DomainBounds = { min?: number; max?: number };

export function outlierContext(all: Anomaly[]): OutlierContext {
  const iqrCards = new Map<string, Anomaly>();
  const domainCells = new Set<string>();
  const domainBounds = new Map<string, DomainBounds>();
  for (const a of all) {
    if (a.category === "profile_summary" && Array.isArray(a.extra?.rules)) {
      for (const r of a.extra.rules as Record<string, unknown>[]) {
        if (r?.kind !== "valeur" || typeof r.column !== "string") continue;
        const min = typeof r.min === "number" ? r.min : undefined;
        const max = typeof r.max === "number" ? r.max : undefined;
        if (min == null && max == null) continue;
        const prev = domainBounds.get(r.column) ?? {};
        domainBounds.set(r.column, {
          min: min == null ? prev.min : prev.min == null ? min : Math.max(prev.min, min),
          max: max == null ? prev.max : prev.max == null ? max : Math.min(prev.max, max),
        });
      }
    }
    if (a.category === "outlier_iqr" && a.row_index == null && a.column_name) iqrCards.set(a.column_name, a);
    if (DOMAIN_CATEGORIES.has(a.category) && a.row_index != null && a.column_name) {
      domainCells.add(`${a.row_index}|${a.column_name}`);
    }
  }
  return { iqrCards, domainCells, domainBounds };
}

export const isOutlierCategory = (category: string): boolean =>
  category === "outlier_iqr" || category === "outlier_iforest";

/**
 * Explication affichée : une ou deux phrases sans jargon pour les atypiques, le texte du
 * détecteur pour les autres catégories (inchangé).
 */
export function plainExplanation(a: Anomaly, ctx?: OutlierContext): string {
  const extra = (a.extra ?? {}) as Record<string, unknown>;
  if (a.category === "outlier_iqr") {
    const range = usualRange(
      extra,
      a.column_name ? ctx?.iqrCards.get(a.column_name) : undefined,
      a.column_name ? ctx?.domainBounds.get(a.column_name) : undefined,
    );
    const usual = range ? ` (${range})` : "";
    if (a.row_index != null) {
      const bigger = extra.side !== "basse";
      const strong = extra.level === "extreme" ? "bien plus" : "plus";
      const domain =
        (a.case_detectors ?? []).some((d) => DOMAIN_CATEGORIES.has(d.category)) ||
        Boolean(a.column_name && ctx?.domainCells.has(`${a.row_index}|${a.column_name}`));
      return (
        `Ligne ${a.row_index + 1} · ${a.column_name ?? "?"} = ${cellValue(a)}. ` +
        `Cette valeur est ${strong} ${bigger ? "grande" : "petite"} que les autres de la colonne${usual}. ` +
        (domain ? "Elle est aussi hors du domaine autorisé : probablement une erreur." : "À vérifier.")
      );
    }
    const n = num(extra, "invalid_count");
    const lows = num(extra, "low_count") ?? 0;
    const highs = num(extra, "high_count") ?? 0;
    const sens = lows === 0 ? "bien plus grandes" : highs === 0 ? "bien plus petites" : "bien plus grandes ou plus petites";
    return (
      `Colonne ${a.column_name ?? "?"} : ${n != null ? n.toLocaleString("fr-FR") : "plusieurs"} valeur(s) sont ${sens} ` +
      `que les autres${usual}. Ce n’est pas forcément une erreur : à vérifier ligne par ligne.`
    );
  }
  if (a.category === "outlier_iforest") {
    const names = driverColumns(extra).slice(0, 2);
    const surtout = names.length ? ` (surtout ${names.join(" et ")})` : "";
    if (a.row_index != null) {
      const confirmed = names.find((c) => ctx?.domainCells.has(`${a.row_index}|${c}`));
      return (
        `Ligne ${a.row_index + 1}. Cette ligne ressemble très peu aux autres quand on regarde plusieurs colonnes ` +
        `ensemble${surtout}. ` +
        (confirmed
          ? `La valeur de ${confirmed} est aussi hors du domaine autorisé : probablement une erreur.`
          : "Aucune valeur n’est forcément fausse seule, mais la combinaison est très rare. À vérifier.")
      );
    }
    const n = num(extra, "invalid_count");
    return (
      `${n != null ? n.toLocaleString("fr-FR") : "Des"} ligne(s) ressemblent très peu aux autres quand on regarde ` +
      `plusieurs colonnes ensemble. Aucune valeur n’est forcément fausse seule, mais ces combinaisons sont très ` +
      `rares. À vérifier ligne par ligne.`
    );
  }
  return a.explanation;
}

/** « Détails techniques » d'un atypique : seuils, multiples d'IQR, z robuste, scores, texte du détecteur. */
export function technicalDetails(a: Anomaly): [string, string][] {
  const extra = (a.extra ?? {}) as Record<string, unknown>;
  const rows: [string, string][] = [];
  const add = (label: string, v: number | null, digits = 2) => {
    if (v != null) rows.push([label, v.toLocaleString("fr-FR", { maximumFractionDigits: digits })]);
  };
  if (a.category === "outlier_iqr") {
    const low = num(extra, "low");
    const high = num(extra, "high");
    if (low != null && high != null) {
      rows.push(["Seuils IQR (Q1 − 1,5×IQR ; Q3 + 1,5×IQR)", `[${formatNumber(low)} ; ${formatNumber(high)}]`]);
    }
    add("Distance au seuil (multiples de l’IQR)", num(extra, "iqr_distance"));
    add("z robuste", num(extra, "robust_z"));
    add("Médiane", num(extra, "median"));
    add("Q1", num(extra, "q1"));
    add("Q3", num(extra, "q3"));
    add("IQR", num(extra, "iqr"));
    add("Valeurs très atypiques (au-delà de Q ± 3×IQR)", num(extra, "extreme_count"), 0);
    if (extra.level) rows.push(["Niveau", extra.level === "extreme" ? "très atypique (au-delà de 3×IQR)" : "atypique"]);
    if (extra.scale) rows.push(["Échelle", extra.scale === "log" ? "logarithmique (colonne très asymétrique)" : "linéaire"]);
  }
  if (a.category === "outlier_iforest") {
    add("Score Isolation Forest", num(extra, "score"), 3);
    add("Seuil du score", num(extra, "score_threshold"), 3);
    if (extra.priority) rows.push(["Priorité", String(extra.priority)]);
    const list = drivers(extra);
    if (list.length) {
      rows.push([
        "Colonnes qui expliquent l’écart",
        list
          .map(
            (d) =>
              `${d.column} = ${d.value != null ? formatNumber(d.value) : "?"} (habituel ${
                d.typical != null ? formatNumber(d.typical) : "?"
              }, z robuste ${d.robust_z != null ? formatNumber(d.robust_z) : "?"}, ${
                d.contribution_pct != null ? formatNumber(d.contribution_pct) : "?"
              } % de l’écart)`,
          )
          .join(" ; "),
      ]);
    }
    if (Array.isArray(extra.features) && a.row_index == null) {
      rows.push(["Colonnes utilisées", (extra.features as unknown[]).map(String).join(", ")]);
    }
  }
  rows.push(["Texte du détecteur", a.explanation]);
  return rows;
}
