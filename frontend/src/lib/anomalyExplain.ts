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

  switch (a.category) {
    case "missing": {
      const n = num(extra, "null_count");
      if (a.row_index != null) {
        return {
          pourquoi: `Sur ${L}, la variable ${c} n’a aucune valeur renseignée (${val}). Sans cette information, on ne peut pas produire un indicateur fiable pour cet enregistrement.`,
          methode: `Contrôle cellule par cellule : détection d’une cellule vide (NaN/null) dans ${c} à la ${L}.`,
          impact: `Cet enregistrement sera exclu ou mal compté dans tout calcul portant sur ${c} (taux, moyennes, tableaux croisés).`,
          action: `Vérifier la source pour ${L} / ${c}. Si la non-réponse est légitime, documenter ; sinon saisir la valeur manquante après validation humaine.`,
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

    case "outlier_iqr": {
      const low = num(extra, "low");
      const high = num(extra, "high");
      const q1 = num(extra, "q1");
      const q3 = num(extra, "q3");
      const n = num(extra, "invalid_count");
      const bornes =
        low != null && high != null
          ? `[${low.toFixed(2)} ; ${high.toFixed(2)}]`
          : "l’intervalle IQR";
      if (a.row_index != null) {
        return {
          pourquoi: `À la ${L}, ${c} = « ${val} » sort de ${bornes}. Ce n’est pas forcément une erreur : cas rare possible, mais à contrôler (saisie 999, unité fausse, etc.).`,
          methode: `IQR univarié sur ${c}${
            q1 != null && q3 != null
              ? ` (Q1=${q1.toFixed(2)}, Q3=${q3.toFixed(2)}, seuil ±1,5×IQR)`
              : " (seuil ±1,5×IQR)"
          }.`,
          impact: `Cette seule valeur peut tirer la moyenne / le total de ${c} si elle est erronée.`,
          action: `Classe « à vérifier » : confirmer « ${val} » pour ${L}/${c} auprès de la source, puis corriger ou conserver avec justification.`,
        };
      }
      return {
        pourquoi: `Sur ${c}, ${n ?? "plusieurs"} valeur(s) sont hors ${bornes}. Le prototype les signale sans les condamner automatiquement.`,
        methode: `Distribution empirique de ${c} → Q1/Q3 → bornes IQR.`,
        impact: `Les statistiques descriptives de ${c} sont sensibles à ces extrêmes.`,
        action: `Passer en revue les lignes signalées pour ${c} ; valider humainement chaque cas.`,
      };
    }

    case "outlier_iforest": {
      const features = strList(extra, "features", 8);
      const score = num(extra, "score");
      const drivers = Array.isArray(extra.top_drivers)
        ? (extra.top_drivers as { feature?: string; value?: number; z?: number }[])
            .slice(0, 3)
            .map((d) =>
              d.feature
                ? `${d.feature}=${d.value}${d.z != null ? ` (z≈${Number(d.z).toFixed(2)})` : ""}`
                : "",
            )
            .filter(Boolean)
            .join(" ; ")
        : "";
      if (a.row_index != null) {
        return {
          pourquoi: `La ${L} a un profil multivarié inhabituel${
            score != null ? ` (score Isolation Forest = ${score.toFixed(3)})` : ""
          }. Chaque variable peut sembler « normale », mais la combinaison est rare.`,
          methode: `Isolation Forest sur [${features || "variables numériques"}]${
            drivers ? `. Principaux écarts : ${drivers}` : ""
          }.`,
          impact: `Dossier potentiellement aberrant pour l’analyse croisée — ou profil rare légitime (réfugié, grand ménage, etc.).`,
          action: `Ne jamais corriger sur ce seul signal. Ouvrir ${L}, contrôler les variables citées, puis décider.`,
        };
      }
      return {
        pourquoi: `${num(extra, "invalid_count") ?? "Des"} ligne(s) sont isolées dans l’espace multidimensionnel (${
          features || "plusieurs variables"
        }).`,
        methode: `Isolation Forest (contamination≈5 %)${
          extra.sampled ? `, sur échantillon de ${String(extra.sample_size)} lignes` : ""
        }.`,
        impact: `Aide à repérer des dossiers « étranges » sans règle métier écrite — faux positifs possibles.`,
        action: `Traiter chaque ligne listée en « à vérifier » avec un agent humain.`,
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
      return {
        pourquoi: `À la ${L}, ${c} vaut « ${val} » : date ${problem}.`,
        methode: `Lecture de la date (format AAAA-MM-JJ puis JJ/MM/AAAA) ; refus des dates impossibles (31/02), antérieures à 1900 ou postérieures à aujourd’hui.`,
        impact: `Âges, durées et périodes de collecte calculés à partir de ${c} seront faux pour cet enregistrement.`,
        action: `Saisir la date correcte d’après le questionnaire, ou rejeter si la valeur est vérifiée.`,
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
