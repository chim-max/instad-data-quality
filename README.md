"""
INSTAD Data Quality AI
======================

Prototype local — Concours National de Prototypage IA de Djibouti
Volet 1, Défi 2 : IA pour la gouvernance des données publiques et l'aide à la décision.

Ce projet est **indépendant** de INSTAD Insight AI.

## Fonctionnalités Phase 1 + Phase 2 (partielle)

- Import CSV / Excel (`.xlsx`) / SPSS (`.sav`)
- Conservation sécurisée de l'original (SHA-256, dossiers séparés)
- Aperçu du dataset
- Profil général (types, manquants, uniques)
- Détection des valeurs manquantes et des doublons
- **Validité des codes SPSS** (hors domaine vs libellés de valeurs)
- Score de qualité transparent /100 (complétude + unicité + validité si dictionnaire)
- Dictionnaire SPSS + export CSV/Excel du dictionnaire uniquement
- Interface web en français
- Fichiers synthétiques de démonstration (dont `collecte_djibouti_demo.sav`)
- Tests automatiques Pytest

**Encore Phase 2 (à venir)** : cohérence inter-colonnes, IQR, Isolation Forest, validation humaine, copie corrigée, rapport PDF.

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
cd C:\Users\hp\Documents\nstad-data-quality-ai
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
python backend\scripts\generate_samples.py
```

### 2. Frontend

```powershell
cd C:\Users\hp\Documents\nstad-data-quality-ai\frontend
npm install
```

Le fichier `frontend\.env.local` pointe déjà vers `http://127.0.0.1:8000/api/v1`.

## Lancement

Ouvrir **deux** terminaux PowerShell.

### Terminal A — API

```powershell
cd C:\Users\hp\Documents\nstad-data-quality-ai
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "$PWD\backend"
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Documentation interactive : http://127.0.0.1:8000/docs

### Terminal B — Interface

```powershell
cd C:\Users\hp\Documents\nstad-data-quality-ai\frontend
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
cd C:\Users\hp\Documents\nstad-data-quality-ai
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "$PWD\backend"
pytest backend\tests -v
```

## Sécurité (Phase 1)

- Extensions limitées à `.csv` et `.xlsx`
- Taille max. 20 Mo
- Noms de fichiers nettoyés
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
