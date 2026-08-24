# Préparation — réception manuel INSTAD + nom d’enquête

## Ce que le directeur va fournir
1. **Nom / code de l’enquête**
2. **Manuel de collecte** (règles métier écrites)
3. (Idéalement) confirmation que les 31 `.sav` correspondent bien à cette enquête

## Ce qu’on a déjà
- Les 31 `.sav` avec dictionnaires embarqués (`S00`…`S12`)
- Inventaire métadonnées dans `data/exports/sav_inventory/`
- Moteur Phase 2 : manquants, doublons, domaines SPSS, cohérence générique, IQR, Isolation Forest
- Fichier modèle de règles : `backend/app/rules/instad_rules.example.yaml`

## Dès réception du manuel — checklist solo
1. Copier le manuel dans `docs/manuels/` (PDF/Word) — **ne pas committer** s’il est sensible
2. Dupliquer le modèle :
   ```powershell
   copy backend\app\rules\instad_rules.example.yaml backend\app\rules\instad_rules.yaml
   ```
3. Remplir dans `instad_rules.yaml` :
   - `enquete.code` / `enquete.titre`
   - `domaines` (codes autorisés si le manuel complète SPSS)
   - `bornes` (âge min/max, tailles…)
   - `coherence` (si A alors B)
   - `atypiques.variables_iqr` / `variables_iforest`
4. Relancer une analyse sur `S00` ou `S12` pour valider
5. Mettre à jour la présentation jury avec le **vrai nom d’enquête**

## Important sur les anomalies « atypiques »
- Elles apparaissent en **« À vérifier »** (orange), **pas** en « Erreur certaine » (rouge)
- Filtre UI : catégorie `Atypique IQR` / `Atypique Isolation Forest`, ou sévérité « À vérifier »
- Isolation Forest explique la **combinaison de colonnes** + les variables les plus contributives (écarts σ)
- IQR explique la **colonne + bornes Q1/Q3**

## Ce qu’il ne faut pas faire
- Ne pas coller de lignes individuelles dans le YAML
- Ne pas committer `instad_rules.yaml` s’il contient des infos internes sensibles (garder l’example versionné)
