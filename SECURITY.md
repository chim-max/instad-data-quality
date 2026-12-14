# Sécurité — Data Trust (INSTAD Data Quality AI)

Ce document décrit les protections en place et les contrôles à lancer avant chaque livraison.

## 1. Fichiers téléversés

Tout fichier est vérifié **avant** que pandas ou pyreadstat ne l'ouvre
(`backend/app/core/upload_security.py`, appelé depuis `app/core/security.py:check_upload`).
Ces contrôles s'appliquent aux deux routes d'envoi (`POST /api/v1/analyses` et
`POST /api/v1/preprocessing`) et à l'interface Gradio (`/preprocessing`).

| Contrôle | Code renvoyé |
|---|---|
| Extension autorisée (`.csv`, `.xlsx`, `.sav` ; `.xls` en prétraitement seulement) | `bad_extension` (422) |
| Fichier vide | `empty` (422) |
| Taille maximale (`MAX_UPLOAD_MB`, 50 Mo par défaut), lecture interrompue au-delà | `too_large` (413) |
| CSV contenant du binaire, ou un exécutable, une archive, un PDF ou un script déguisé | `binary_csv` / `disguised` (422) |
| Octets d'en-tête `.sav` (`$FL2`/`$FL3`) et `.xls` (OLE2) | `bad_magic` (422) |
| `.xlsx` : zip valide, structure de classeur, macros (`vbaProject.bin`) ou objets intégrés, chemins piégés (« zip slip »), bombe zip | `bad_zip`, `bad_xlsx`, `macro_or_embedded`, `zip_path`, `zip_bomb` (422) |
| Nombre maximal de lignes et de colonnes | `too_many_rows` / `too_many_columns` (422) |
| Antivirus ClamAV (optionnel, `CLAMAV_ENABLED=1`) | `virus` / `av_unavailable` (422) |

Les réponses d'erreur ont la forme `{"detail": {"code": "...", "message": "..."}}`. Le message est en français et peut être affiché à l'utilisateur.

Le fichier est stocké sous un **nom uuid généré**. Le nom choisi par l'utilisateur ne touche jamais le disque : il est seulement nettoyé et affiché. Le fichier original n'est jamais modifié, et son empreinte SHA-256 est revérifiée à chaque export. En cas de refus après enregistrement (fichier illisible, limites dépassées, délai dépassé), les copies sont supprimées.

`defusedxml` est installé : openpyxl l'utilise automatiquement pour lire les `.xlsx`, ce qui protège contre les entités XML externes et les attaques de type « billion laughs ».

## 2. Fichiers exportés : injection de formules

Toute cellule texte qui commence par `=`, `+`, `@`, une tabulation, ou `-` suivi de texte est préfixée d'une apostrophe (`neutralize_formulas`). Excel ou LibreOffice ne l'exécutent donc pas comme une formule. Les nombres négatifs (`-5`) restent inchangés.

Cette protection s'applique aux exports suivants :
- le fichier corrigé (CSV et XLSX) ;
- le dictionnaire SPSS ;
- le CSV nettoyé du prétraitement (API et Gradio).

Dans le rapport HTML, toutes les valeurs sont échappées et il n'y a aucun script.

## 3. Limites contre l'épuisement des ressources

| Réglage (variable d'environnement) | Défaut |
|---|---|
| `INSTAD_DQ_MAX_ROWS` / `INSTAD_DQ_MAX_COLUMNS` | 1 000 000 / 500 |
| `INSTAD_DQ_ANALYSIS_TIMEOUT_SECONDS` (au-delà : 504 `analysis_timeout`) | 120 |
| `INSTAD_DQ_MAX_CONCURRENT_ANALYSES` (au-delà : 429 `too_many_analyses`) | 2 |
| `INSTAD_DQ_TEMP_TTL_MINUTES` : purge des sessions de prétraitement, des exports et des téléchargements Gradio | 60 |
| `INSTAD_DQ_RATE_LIMIT_UPLOAD` / `INSTAD_DQ_RATE_LIMIT_PREPROCESSING` (par IP, slowapi ; au-delà : 429 `rate_limited`) | 10/minute, 20/minute |

## 4. API

- **CORS :** seule l'origine du frontend est autorisée (`FRONTEND_ORIGINS`, séparées par des virgules). `*` est refusé au démarrage. Aucun cookie n'est accepté (`allow_credentials=False`).
- **Erreurs :** `INSTAD_DQ_DEBUG=false` par défaut. Une erreur inattendue renvoie `500 « Erreur interne du serveur. »`, sans trace ni chemin. Les journaux ne contiennent que le type d'erreur, jamais le contenu des fichiers.
- **En-têtes :** `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, ainsi qu'une CSP stricte (`default-src 'none'`, `frame-ancestors 'none'`) et `X-Frame-Options: DENY` sur l'API.
- **Exceptions à la CSP stricte :** Gradio (`/preprocessing`) et la documentation (`/docs`, `/redoc`) chargent leurs propres scripts. Ils ne reçoivent que `frame-ancestors 'self'` plus les origines du frontend, ce qui permet de les intégrer dans un iframe du frontend si besoin.
- **Frontend :** en-têtes `nosniff`, `Referrer-Policy`, `X-Frame-Options` et `Permissions-Policy` (`frontend/next.config.ts`).

## 5. Injections (revue de code)

- **SQL :** toutes les requêtes passent par l'ORM SQLAlchemy, avec des paramètres liés. Seule exception : la migration `ALTER TABLE` (`app/database/session.py`). Elle est construite à partir d'une liste constante, et chaque identifiant est revérifié par une expression régulière.
- **Désérialisation :** aucun `pickle`, `joblib`, `eval`, `exec` ni `yaml.load` sur des données utilisateur. Les règles YAML sont lues avec `yaml.safe_load`.
- **Frontend :** aucun `dangerouslySetInnerHTML` ni `innerHTML`. Les valeurs des cellules et les textes d'anomalies passent par l'échappement de React.

## 6. Secrets

- `.env`, `.env.*` (sauf `.env.example`), les bases `*.db`/`*.sqlite`, les clés `*.pem`/`*.key` et les données téléversées sont dans `.gitignore`.
- L'historique git a été vérifié : aucun `.env`, aucune base et aucune clé n'y figure.
- Les clés d'API (par exemple OpenRouter) vont **uniquement** dans les variables d'environnement du serveur. Elles ne vont jamais dans le frontend : toute variable `NEXT_PUBLIC_*` est publique. Le frontend ne contient que `NEXT_PUBLIC_API_URL`.
- Modèle de configuration sans secret : `backend/.env.example`.

## 7. Contrôles à lancer (et en CI : `.github/workflows/security.yml`)

```powershell
# Backend
cd backend
py -m pytest
py -m pip_audit -r requirements.txt

# Frontend
cd frontend
npx tsc --noEmit
npm audit --omit=dev
```

**Ne jamais lancer `npm audit fix --force`.** Les mises à jour majeures se font à la main, une par une, puis on relance les tests. Les versions Python sont épinglées (`==`) dans `backend/requirements.txt`.
