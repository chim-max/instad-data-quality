# Démonstration DG — INSTAD Data Quality AI

Document de présentation urgente pour le Directeur général de l’INSTAD.

## Objectif du prototype

Montrer qu’un agent peut, **en local et sans Internet**, importer un fichier de collecte brut (CSV/Excel), **protéger l’original**, obtenir un **aperçu**, détecter les **valeurs manquantes** et les **doublons**, et lire un **score initial transparent**.

Prototype du Concours National de Prototypage IA — Volet 1, Défi 2.

## État actuel — Phase 1 + SPSS exploratoire (opérationnel)

| Capacité | Statut |
|----------|--------|
| Import CSV / Excel / SPSS (`.sav`) | Opérationnel |
| Conservation de l’original + SHA-256 | Opérationnel |
| Copie de travail | Opérationnel |
| Aperçu et profil | Opérationnel |
| Dictionnaire SPSS (libellés, codes, manquants définis) | Opérationnel |
| Export dictionnaire seul (CSV/Excel) | Opérationnel |
| Valeurs manquantes | Opérationnel |
| Doublons | Opérationnel |
| Score initial (complétude + unicité) | Opérationnel |
| Historique SQLite | Opérationnel |
| IQR / Isolation Forest | **Non opérationnel** (Phase 2) |
| Corrections / validation humaine | **Non opérationnel** (Phase 2) |
| Rapport PDF | **Non opérationnel** (Phase 2) |

Badge affiché dans l’interface : **Prototype – Phase 1 + SPSS**.

## Parcours de démonstration (5 minutes)

1. Ouvrir http://127.0.0.1:3000 — tableau de bord.
2. Cliquer **Lancer une nouvelle analyse**.
3. Importer `data\samples\collecte_djibouti_anomalies.csv`.
4. Attendre le message de chargement, puis la redirection vers les résultats.
5. Montrer dans l’ordre :
   - **Identité** du fichier ;
   - **Original protégé** + empreinte SHA-256 ;
   - **Score initial** et l’explication Phase 1 ;
   - **Résumé** manquants / doublons ;
   - **Aperçu** (cellules « manquant ») ;
   - **Liste des anomalies** ;
   - carte **Prochaine étape : contrôle intelligent** (Phase 2, non opérationnelle).
6. Ouvrir **Historique** pour montrer la traçabilité.

## Fichier à importer

```text
C:\Users\hp\Documents\nstad-data-quality-ai\data\samples\collecte_djibouti_anomalies.csv
```

Données **entièrement fictives** (collecte statistique imaginaire à Djibouti). Aucune donnée confidentielle réelle.

### Résultats attendus (ordre de grandeur)

- Environ **328 lignes**, **8 colonnes**
- Score initial élevé mais **inférieur à 100** (manquants + doublons)
- Anomalies de type valeurs manquantes et doublons
- Statut **Original protégé**
- Empreinte SHA-256 affichée et recopiable

## Commandes Windows — lancement

Ouvrir **deux** fenêtres PowerShell.

### Terminal A — Backend

```powershell
cd C:\Users\hp\Documents\nstad-data-quality-ai
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "$PWD\backend"
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

API : http://127.0.0.1:8000  
Docs : http://127.0.0.1:8000/docs

### Terminal B — Frontend

```powershell
cd C:\Users\hp\Documents\nstad-data-quality-ai\frontend
npm run dev
```

Interface : http://127.0.0.1:3000

### Tests (optionnel avant la démo)

```powershell
cd C:\Users\hp\Documents\nstad-data-quality-ai
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "$PWD\backend"
pytest backend\tests -v
```

## Script oral (très court)

1. **Problème** : l’INSTAD reçoit des fichiers de collecte encore bruts (manquants, doublons, formats incertains). Il faut un outil local d’aide à l’appurement, sans exposer les données.
2. **Import** : nous chargeons un fichier synthétique de démonstration.
3. **Protection** : l’original est stocké à part, avec empreinte SHA-256 ; seule une copie est analysée.
4. **Détection** : le prototype signale déjà les valeurs manquantes et les doublons, en langage simple.
5. **Score** : un score initial transparent, basé pour l’instant sur la complétude et l’unicité.
6. **Phase 2** : types/formats, règles métier, valeurs atypiques (IQR, Isolation Forest), validation humaine, copie corrigée et rapport — clairement annoncés comme **à venir**.
7. **Demande** : un fichier officiel **anonymisé** et les **règles métier** INSTAD pour calibrer la Phase 2.

## Limites actuelles

- Pas encore de contrôle de types/dates/listes autorisées.
- Pas de règles d’incohérence inter-colonnes.
- Pas de détection d’atypiques (IQR / Isolation Forest).
- Pas de correction, ni de validation humaine, ni de rapport PDF.
- Fonctionne uniquement en local ; pas de déploiement Internet.
- Prototype de démonstration, pas une version définitive de production.

## Procédure de secours (frontend indisponible)

1. Vérifier le backend : http://127.0.0.1:8000/api/v1/health
2. Utiliser la documentation interactive : http://127.0.0.1:8000/docs
3. Importer via `POST /api/v1/analyses` (bouton « Try it out ») avec le fichier synthétique.
4. Lire le JSON : score, profil, anomalies, SHA-256.
5. Vérifier l’intégrité : `GET /api/v1/analyses/{id}/integrity`
6. Si besoin, relancer le frontend :

```powershell
cd C:\Users\hp\Documents\nstad-data-quality-ai\frontend
npm run dev
```
