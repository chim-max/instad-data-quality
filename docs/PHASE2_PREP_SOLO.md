# Phase 2 — Ce qu’il faut + plan solo avec tes 31 `.sav`

## 1. La bonne nouvelle (très importante)

Un fichier **SPSS `.sav` contient souvent déjà son dictionnaire** :
- noms des variables
- libellés des variables
- libellés des valeurs codées (1=Homme, 2=Femme…)
- parfois les manquants définis (99, 9, etc.)

Donc : **le directeur a peut‑être « envoyé les dictionnaires » sans fichier Word séparé** — ils sont **dans** les `.sav`.

Tu n’as **pas besoin** d’aller voir un agent pour commencer. Tu peux inventaire **seul**, en local, **sans lire les lignes confidentielles**.

---

## 2. Ce qu’il faut pour démarrer la Phase 2

### Minimum viable (pour coder Phase 2)
| Besoin | Pourquoi | Comment l’obtenir seul |
|--------|----------|------------------------|
| **1–3 fichiers pilotes** `.sav` (pas 31) | Calibrer règles sans te noyer | Inventaire → choisir les plus riches en libellés |
| **Dictionnaire** (embarqué ou externe) | Définir domaines / codes valides | Script d’inventaire + écran Dictionnaire de l’app |
| **Anomalies cibles** | Validité, cohérence, atypiques | Déduire des codes + règles simples (âge, sexe, région…) |
| **Décision produit** | Humain dans la boucle | Déjà actée : jamais de correction auto |
| **Jeux de test** | Mesurer détection / faux positifs | Garder aussi les samples synthétiques du repo |

### Idéal (plus tard, pas bloquant aujourd’hui)
- Nom officiel de l’enquête / millésime
- Règles métier INSTAD écrites (ex. âge étudiant ≤ 28)
- Un extrait **anonymisé** validé pour la démo jury
- Confirmation des formats prioritaires

**Tu peux commencer Phase 2 sans le nom de l’enquête** si le dictionnaire embarqué est bon.

---

## 3. Plan d’action solo — maintenant

### Étape A — Ranger (5 min)
1. Crée un dossier **hors OneDrive public** si possible, ex. :
   `C:\Users\hp\Documents\nstad-data-quality-ai\data\incoming_sav\`
2. Copies-y les **31** `.sav` (copie, ne touche pas aux originaux du directeur).
3. Ne les commit **jamais** dans Git.

### Étape B — Inventaire métadonnées (10–20 min)
Dans PowerShell, à la racine du projet :

```powershell
cd C:\Users\hp\Documents\nstad-data-quality-ai
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "$PWD\backend"
python backend\scripts\inventory_sav_folder.py "C:\Users\hp\Documents\nstad-data-quality-ai\data\incoming_sav"
```

Le script produit dans `data/exports/sav_inventory/` :
- `inventaire_fichiers_*.csv` — taille, lignes, colonnes, % libellés
- `inventaire_variables_*.csv` — toutes les variables (sans données individuelles)
- `rapport_inventaire_*.md` — résumé lisible

### Étape C — Comprendre ce que tu as (15 min)
Ouvre le CSV fichiers et regarde :
- **`dictionnaire_embarque = oui`** → tu es riche, tu peux piloter Phase 2 dessus
- **`faible/absent`** → noms techniques seulement ; mets-les de côté
- Variables fréquentes sur plusieurs fichiers → **même famille d’enquête** probable
- `file_label` / notes éventuelles → parfois le nom de l’enquête apparaît là

### Étape D — Tester dans l’app (10 min)
1. Démarre backend + frontend
2. Importe **un seul** `.sav` riche en libellés
3. Ouvre **Dictionnaire des variables**
4. Exporte le dictionnaire en CSV (ça, c’est safe : pas les individus)

### Étape E — Choisir le périmètre Phase 2 (décision solo)
Commence **petit** :
1. Validité de base (types, domaines issus des codes du dictionnaire)
2. 3–5 règles de cohérence évidentes (ex. codes hors liste, manquant 99, âge impossible)
3. IQR sur 1–2 variables numériques
4. Isolation Forest plus tard
5. Écran validation humaine ensuite

**Interdit au début :** vouloir les 31 fichiers + toutes les règles métier d’un coup.

---

## 4. Phase 2 — backlog concret (ordre recommandé)

1. **Validité / domaines** à partir du dictionnaire SPSS (codes hors liste → erreur)
2. **Manquants définis SPSS** (99, 9…) traités comme manquants « déclarés »
3. **Cohérence** : 3 règles simples dérivées des libellés
4. **Score** : activer la dimension validité (ne plus donner les points « cadeau »)
5. **IQR** → sévérité `to_verify`
6. **Isolation Forest** → `to_verify`
7. **UI validation** (corriger / ignorer / vérifier)
8. **Export copie corrigée** seulement après validation
9. **Rapport** JSON puis PDF

---

## 5. Règles de sécurité (non négociables)

- Travaille **en local** uniquement
- N’envoie **aucun** `.sav` réel dans le chat, GitHub, Drive partagé large, etc.
- Le script d’inventaire est en `metadataonly` : **pas de dump de lignes**
- L’app exporte le **dictionnaire**, pas automatiquement les microdonnées
- Les originaux du directeur restent intacts ; tu travailles sur des **copies**

---

## 6. Si tu es bloqué — diagnostic rapide

| Symptôme | Action |
|----------|--------|
| Script dit « dossier introuvable » | Vérifie le chemin, crée `data/incoming_sav` |
| 0 fichier trouvé | Extension `.sav` / `.SAV`, pas dans un zip non extrait |
| Dict faible partout | Cherche un PDF/Word « codebook » à côté ; sinon Phase 2 sur samples synthétiques d’abord |
| Fichiers illisibles | Note le nom + erreur ; un format / corruption possible |
| Tu ne sais toujours pas l’enquête | Ce n’est **pas bloquant** si libellés + codes sont là |

---

## 7. Réponse courte à ta question

**Pour commencer Phase 2 il te faut :**  
des dictionnaires exploitables + 1 à 3 fichiers pilotes + des règles simples + la discipline « humain dans la boucle ».

**Avec tes 31 `.sav` :**  
inventaire solo → tu sauras **tout seul** s’ils ont déjà les dictionnaires dedans → tu choisis 1–3 pilotes → on enchaîne Phase 2 dessus.

Quand l’inventaire a tourné, ouvre le rapport et dis-moi juste (sans données) :
- combien de fichiers `dictionnaire_embarque = oui`
- le % libellés du meilleur fichier  
et on démarre Phase 2 sur ce périmètre.
