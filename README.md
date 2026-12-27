"""
INSTAD Data Quality AI
======================

Prototype local — Concours National de Prototypage IA de Djibouti
Volet 1, Défi 2 : IA pour la gouvernance des données publiques et l'aide à la décision.

Ce projet est **indépendant** de INSTAD Insight AI.

## Fonctionnalités (Phase 1 + Phase 2)

- Import CSV / Excel / SPSS (`.sav`)
- Original protégé (SHA-256) + copie de travail
- Manquants, doublons, **validité des codes SPSS**
- **Cohérence** (âges, tailles, revenus, statut/âge)
- **Atypiques** : IQR + Isolation Forest (« à vérifier »)
- Score /100 sur les 5 dimensions (activées selon détecteurs)
- **Validation humaine** des propositions + **copie corrigée** (exports/)
- **Rapport** HTML/JSON (imprimable PDF, sans microdonnées)
- Dictionnaire SPSS + export dictionnaire seul
- Tests Pytest

**Phase 2 v0.3.0** — prototype concours prêt pour démo live.

## Architecture

```text
instad-data-quality-ai/
  frontend/     Next.js + TypeScript + Tailwind + Recharts
  backend/      FastAPI + Pandas + SQLite
  data/
    originals/  Fichiers originaux (jamais modifiés)
    working/    Copies de travail
    exports/    Exports futurs
    samples/    Jeux synthétiques
  docs/
```

## Prérequis (Windows)

- Python 3.11+ (testé avec 3.13)
- Node.js 20+ et npm
- PowerShell

## Installation

### 1. Backend

```powershell
# depuis la racine du dépôt
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
python backend\scripts\generate_samples.py
```

### 2. Frontend

```powershell
cd frontend
npm install
```

Le fichier `frontend\.env.local` pointe déjà vers `http://127.0.0.1:8000/api/v1`.

## Lancement

### Démarrage rapide (à copier-coller)

Backend — depuis la racine du dépôt :

```powershell
cd backend
py -m uvicorn app.main:app --reload --reload-dir app --host 127.0.0.1 --port 8000
```

Frontend — dans un **second** terminal, depuis la racine du dépôt :

```powershell
cd frontend
npm run dev
```

- API : http://127.0.0.1:8000/docs · Interface : http://127.0.0.1:3000
- Garder `--reload-dir app` : sans lui, le serveur redémarre dès qu’un fichier `.py` change
  ailleurs dans `backend` (tests, scripts), ce qui interrompt une analyse de classeur en cours.
- Arrêter un serveur : `Ctrl+C` dans son terminal.

### Installation complète (environnement virtuel)

Ouvrir **deux** terminaux PowerShell.

### Terminal A — API

```powershell
# depuis la racine du dépôt
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "$PWD\backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --reload-dir backend\app --host 127.0.0.1 --port 8000
```

> Astuce perf : `--reload-dir backend\app` évite de rescanner tout le monorepo (dont `data/`).
Documentation interactive : http://127.0.0.1:8000/docs

### Terminal B — Interface

```powershell
cd frontend
npm run dev
```

Interface : http://127.0.0.1:3000

## Parcours de démonstration

1. Ouvrir http://127.0.0.1:3000
2. Aller sur **Nouvelle analyse**
3. Importer `data\samples\collecte_djibouti_anomalies.csv`
4. Consulter le score, l'aperçu et la liste des anomalies
5. Comparer avec `collecte_djibouti_propre.csv` si besoin

## Tests

```powershell
# depuis la racine du dépôt
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "$PWD\backend"
pytest backend\tests -v
```

## Sécurité

Détail complet et contrôles à lancer : [SECURITY.md](SECURITY.md).

- Extensions limitées à `.csv`, `.xlsx` et `.sav`, avec vérification du contenu réel
  (octets d'en-tête, macros, bombe zip) avant toute lecture
- Taille max. 50 Mo (`MAX_UPLOAD_MB`), limites de lignes / colonnes, délai d'analyse
- Fichier stocké sous un nom uuid ; nom d'origine nettoyé, pour l'affichage seulement
- Formules neutralisées dans les fichiers exportés (CSV / Excel)
- Original jamais écrasé
- Empreinte SHA-256 stockée
- Aucun envoi vers un service cloud / API externe
- Aucune correction automatique (validation humaine prévue Phase 2)

## Données de démonstration

Les fichiers dans `data/samples/` sont **entièrement fictifs**. Voir `data/samples/ANOMALIES_DOCUMENTATION.md`.

## Docker (optionnel)

```powershell
docker compose up --build
```

Le développement Phase 1 privilégie le lancement local ci-dessus.

## Prochaine étape proposée (non implémentée)

**Phase 2** : détecteurs de validité (types, dates, listes autorisées), règles d'incohérence inter-colonnes, détection d'atypiques (IQR + Isolation Forest en « À vérifier »), et écran de validation humaine des propositions de correction.
