# Architecture Phase 1 — INSTAD Data Quality AI

## Objectif

Prototype local d'analyse de qualité de données pour le Concours National de Prototypage IA (Djibouti), Volet 1 Défi 2.

## Décisions techniques

| Décision | Raison |
|----------|--------|
| Monorepo `frontend/` + `backend/` + `data/` | Séparation claire UI / API / fichiers, démarrage simple sous Windows |
| FastAPI + Pandas | Endpoints rapides à documenter, analyse tabulaire mature |
| SQLite | Aucune dépendance cloud ; traçabilité analyses / anomalies / décisions |
| Dossiers `originals` / `working` / `exports` | Jamais écraser l'original ; SHA-256 pour intégrité |
| Score pondéré transparent | Explicable pour un agent non informaticien ; poids configurables |
| Stubs correction / Isolation Forest / PDF | Architecture prête sans sur-scope Phase 1 |
| Données synthétiques uniquement | Aucune donnée confidentielle réelle INSTAD |

## Flux Phase 1

```text
Upload CSV/XLSX
  → validation extension + taille + nom
  → copie dans data/originals/ (immuable)
  → copie dans data/working/
  → profil Pandas
  → détection manquants + doublons
  → score (complétude + unicité actives)
  → persistance SQLite
  → UI aperçu / score / anomalies
```

## Phases suivantes (non implémentées)

- Phase 2 : validité (types/dates/domaines), cohérence, IQR + Isolation Forest, validation humaine des corrections
- Phase 3 : copie corrigée, rapport d'export, UI validation complète
