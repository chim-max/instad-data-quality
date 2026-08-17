# Documentation des anomalies injectées (données fictives)

Ces fichiers sont **entièrement synthétiques**. Aucune donnée réelle de l'INSTAD.

- Fichier propre : `collecte_djibouti_propre.csv` (320 lignes)
- Fichier avec anomalies : `collecte_djibouti_anomalies.csv` / `collecte_djibouti_anomalies.xlsx` (328 lignes)
- Démo SPSS exploratoire : `collecte_djibouti_demo.sav` (dictionnaire + aperçu limité)

## Inventaire

- Valeurs manquantes : **15**
- Doublons exacts ajoutés : **8**
- Régions invalides : **6**
- Dates mal formatées : **5**
- Âges impossibles : **5**
- Revenus atypiques : **6**
- Incohérences inter-colonnes : **4**

## Détail JSON-like

```
{'missing': [{'row': 206, 'column': 'region'}, {'row': 194, 'column': 'region'}, {'row': 102, 'column': 'region'}, {'row': 306, 'column': 'sexe'}, {'row': 91, 'column': 'sexe'}, {'row': 117, 'column': 'age'}, {'row': 127, 'column': 'age'}, {'row': 68, 'column': 'age'}, {'row': 44, 'column': 'revenu'}, {'row': 128, 'column': 'revenu'}, {'row': 196, 'column': 'revenu'}, {'row': 271, 'column': 'statut'}, {'row': 275, 'column': 'statut'}, {'row': 45, 'column': 'taille_menage'}, {'row': 319, 'column': 'taille_menage'}], 'duplicates': [{'source_row': 51, 'duplicated_as': 320}, {'source_row': 32, 'duplicated_as': 321}, {'source_row': 46, 'duplicated_as': 322}, {'source_row': 33, 'duplicated_as': 323}, {'source_row': 43, 'duplicated_as': 324}, {'source_row': 44, 'duplicated_as': 325}, {'source_row': 56, 'duplicated_as': 326}, {'source_row': 29, 'duplicated_as': 327}], 'invalid_regions': [{'row': 70, 'value': 'Paris'}, {'row': 71, 'value': 'Addis'}, {'row': 72, 'value': 'Unknown'}, {'row': 73, 'value': 'Nairobi'}, {'row': 74, 'value': 'xyz'}, {'row': 75, 'value': 'Région X'}], 'bad_dates': [{'row': 90, 'value': '32/01/2025'}, {'row': 91, 'value': '2025-13-01'}, {'row': 92, 'value': '01-02-25'}, {'row': 93, 'value': 'not-a-date'}, {'row': 94, 'value': '2025/02/30'}], 'impossible_ages': [{'row': 100, 'value': -3}, {'row': 101, 'value': 0}, {'row': 102, 'value': 150}, {'row': 103, 'value': 200}, {'row': 104, 'value': 999}], 'atypical_incomes': [{'row': 110, 'value': 5}, {'row': 111, 'value': 12}, {'row': 112, 'value': 2500000}, {'row': 113, 'value': 3000000}, {'row': 114, 'value': 4500000}, {'row': 115, 'value': 9999999}], 'inconsistencies': [{'row': 120, 'rule': 'retraite_age_min', 'detail': 'Retraité âgé de 25 ans'}, {'row': 121, 'rule': 'etudiant_age_max', 'detail': 'Étudiant âgé de 70 ans'}, {'row': 122, 'rule': 'taille_menage_positive', 'detail': 'Taille du ménage = 0'}, {'row': 123, 'rule': 'revenu_non_negatif', 'detail': 'Revenu négatif pour un actif'}]}
```
