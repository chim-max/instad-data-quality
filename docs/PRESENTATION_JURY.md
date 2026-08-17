# Présentation jury — INSTAD Data Quality AI

**Concours « Défi IA » — Sujet 1 : Gouvernance, données souveraines et cybersécurité**  
**Défi 2 : IA pour la gouvernance des données publiques et l’aide à la décision**

Durée cible : **8–10 minutes** + démo live **3–5 minutes**  
Document de pitch (slides orales). À lire à voix haute ou projeter section par section.

---

## Slide 1 — Accroche (30 s)

**Titre :** INSTAD Data Quality AI  
**Sous-titre :** Un agent local d’appurement pour des données publiques fiables

**À dire :**  
« Avant d’aider à décider, il faut pouvoir faire confiance aux données. Notre prototype détecte les défauts d’un fichier de collecte, explique les anomalies, calcule un score de qualité, et le fait **en local**, sans envoyer de données hors de Djibouti. »

---

## Slide 2 — Contexte TDR (1 min)

**Enjeux du sujet 1**
- Moderniser les services publics
- Améliorer la **gouvernance et la qualité** des données publiques
- Protéger les systèmes et respecter la **souveraineté** des données

**Risque sans encadrement**  
Des données sensibles qui transitent vers des services hors territoire, et des décisions basées sur des fichiers sales.

**Notre positionnement**  
Nous répondons à la **problématique 2** : détecter et traiter les erreurs, doublons, incohérences et manquants dans les bases publiques pour produire des informations fiables pour l’aide à la décision.

---

## Slide 3 — Problématique choisie (45 s)

**Question du TDR**  
Comment utiliser l’IA pour détecter et corriger les erreurs, doublons, incohérences et données manquantes dans les bases publiques ?

**Ce que ça implique concrètement pour l’INSTAD**
- Fichiers de collecte encore bruts (CSV, Excel, SPSS)
- Indicateurs faussés si manquants / doublons / formats / incohérences / atypiques passent inaperçus
- Besoin d’un outil **exécutable**, **testable**, **démontrable** — pas d’une étude théorique

---

## Slide 4 — Livrable attendu vs notre réponse (1 min)

| Attendu TDR | Notre prototype aujourd’hui |
|-------------|-----------------------------|
| Analyser un jeu synthétique | Oui — jeux Djibouti fictifs documentés |
| Détecter manquants | Oui |
| Détecter doublons | Oui |
| Formats invalides | Prévu Phase 2 (architecture prête) |
| Incohérences logiques | Prévu Phase 2 (règles métier) |
| Valeurs atypiques | Prévu Phase 2 (IQR + Isolation Forest) |
| Score de qualité | Oui (transparent, pondéré) |
| Expliquer les anomalies | Oui |
| Proposer corrections / vérifications | Structure prête ; validation humaine Phase 2 |
| Tableau de bord | Oui (score, résumé, historique) |
| Rapport d’anomalies | Oui à l’écran ; export PDF Phase 2 |
| Test devant jury sur un **nouveau fichier** | Oui — import live CSV / Excel / `.sav` |

**Message honnête :**  
« Nous livrons un prototype **fonctionnel** sur le cœur du parcours. La Phase 2 complète le contrôle intelligent et la validation humaine des corrections — sans jamais corriger sans humain. »

---

## Slide 5 — Notre solution en une phrase (20 s)

**INSTAD Data Quality AI** est un prototype **local** qui :
1. importe un fichier de collecte,
2. **protège l’original** (copie de travail + empreinte SHA-256),
3. profile le jeu,
4. détecte les anomalies Phase 1,
5. affiche un **score** et un **tableau de bord**,
6. et pour SPSS, extrait un **dictionnaire des variables** sans exporter les microdonnées.

---

## Slide 6 — Architecture & souveraineté (1 min)

```text
Fichier uploadé
   → originals/  (immuable + SHA-256)
   → working/    (analyse seule)
   → profil + détection + score
   → SQLite (historique)
   → UI Next.js (tableau de bord)
```

**Pourquoi ça répond au TDR « données souveraines »**
- Exécution **100 % locale** (pas de cloud obligatoire)
- Aucune donnée envoyée hors machine
- Original **jamais modifié**
- Export SPSS limité au **dictionnaire** (pas d’export automatique des données individuelles)
- Traçabilité : historique + empreinte

**Stack :** FastAPI + Pandas + SQLite · Next.js · pyreadstat (SPSS)

---

## Slide 7 — Ce que le jury va voir en démo (script 4 min)

### Préparer avant
- Backend : `http://127.0.0.1:8000`
- Frontend : `http://127.0.0.1:3000`
- Fichier A : `data/samples/collecte_djibouti_anomalies.csv`
- Fichier B (optionnel SPSS) : `data/samples/collecte_djibouti_demo.sav`

### Scénario

1. **Tableau de bord** — « Voici l’outil d’aide à la décision : analyses, scores, anomalies. »
2. **Nouvelle analyse** — importer le CSV d’anomalies.
3. Montrer **Original protégé** + SHA-256.
4. Montrer le **score** et expliquer : complétude + unicité actives ; validité / cohérence / atypiques réservés Phase 2.
5. Montrer **manquants** et **doublons** avec explications en français.
6. Montrer l’**aperçu** (cellules « manquant »).
7. (Option) Importer le `.sav` → **Dictionnaire des variables** → export CSV du dictionnaire seul.
8. **Historique** — traçabilité.
9. Dire clairement ce qui est **Phase 2** (carte déjà visible dans l’UI).

### Phrase de clôture démo  
« Sur un fichier que vous nous donnez aujourd’hui, le même parcours s’applique : import, protection, détection, score, explication. »

---

## Slide 8 — Alignement critères d’évaluation (1 min)

| Critère jury | Notre réponse |
|--------------|---------------|
| Taux de détection correcte | Manquants / doublons déterministes et testés (Pytest) ; anomalies synthétiques documentées |
| Taux de faux positifs | Détecteurs Phase 1 simples et explicables ; atypiques Phase 2 en « à vérifier » pour limiter les faux positifs |
| Pertinence des corrections | Aucune correction auto ; propositions structurées ; validation humaine obligatoire (Phase 2) |
| Clarté des explications | Messages en français, catégorie, sévérité, localisation (colonne / ligne) |
| Utilité des indicateurs | Score /100, répartition, historique, intégrité du fichier |

---

## Slide 9 — Jeux de données & dictionnaire (30 s)

**Ressources TDR :** jeux synthétiques + dictionnaire + anomalies connues.

Nous fournissons :
- `collecte_djibouti_propre.csv`
- `collecte_djibouti_anomalies.csv` / `.xlsx`
- `collecte_djibouti_demo.sav`
- `ANOMALIES_DOCUMENTATION.md` (inventaire des défauts injectés)
- Dictionnaire SPSS extrait automatiquement depuis le `.sav`

**Aucun fichier réel confidentiel INSTAD dans la démo.**

---

## Slide 10 — Feuille de route Phase 2 (45 s)

Sans sur-promettre :

1. Validité (types, dates, domaines) — Pandera / règles
2. Cohérence inter-colonnes (règles métier INSTAD)
3. Atypiques : IQR + Isolation Forest (« à vérifier »)
4. Écran de validation humaine (corriger / ignorer / vérifier)
5. Copie corrigée **uniquement après validation**
6. Rapport final (JSON puis PDF)
7. Calibration avec un fichier officiel **anonymisé** + règles métier INSTAD

---

## Slide 11 — Pourquoi nous (30 s)

- **Conforme au TDR** : outil exécutable, pas une présentation PowerPoint seule
- **Souverain** : local, traçable, original intact
- **Honnête** : ce qui marche / ce qui vient est affiché dans l’UI
- **Adapté INSTAD** : formats de collecte (CSV, Excel, SPSS)
- **Prêt pour le jury** : tests automatiques + démo sur nouveau fichier

---

## Slide 12 — Demande & conclusion (30 s)

**Demande au jury / à l’INSTAD**
1. Valider l’approche « humain dans la boucle »
2. Fournir un extrait **anonymisé** et le **dictionnaire / règles métier** pour Phase 2
3. Confirmer les formats prioritaires (CSV, Excel, `.sav`)

**Conclusion**  
« Des données publiques de qualité sont un prérequis à une IA de décision utile. INSTAD Data Quality AI commence par rendre ces défauts **visibles, mesurables et gouvernables** — sur le territoire, sous contrôle humain. »

---

## Annexe A — Phrases anti-piège (si questions)

| Question | Réponse courte |
|----------|----------------|
| « C’est vraiment de l’IA ? » | Oui pour la trajectoire (détection assistée, atypiques ML en Phase 2). Phase 1 pose le socle déterministe + score + gouvernance. L’IA n’est pas un gadget : elle s’active là où le bruit est élevé (atypiques, suggestions). |
| « Où vont les données ? » | Nulle part : disque local + SQLite local. |
| « Vous corrigez automatiquement ? » | Non. Jamais sans validation humaine. |
| « Et les données SPSS confidentielles ? » | Original protégé ; export dictionnaire seulement. |
| « Que manque-t-il pour le livrable complet TDR ? » | Formats invalides, incohérences, atypiques, validation des corrections, rapport PDF — Phase 2, déjà architecturée. |
| « Comment mesurez-vous la détection ? » | Jeux synthétiques à anomalies connues + tests Pytest + démo live. |

---

## Annexe B — Checklist jour J

- [ ] PC chargé, pas de dépendance Internet pour la démo
- [ ] Backend + frontend démarrés
- [ ] Fichier anomalies + fichier `.sav` prêts sur le Bureau / chemin court
- [ ] Navigateur en plein écran, zoom lisible
- [ ] Une personne « orateur », une personne « souris » si possible
- [ ] Plan B : captures / vidéo courte si plantage live
- [ ] Ne pas promettre IQR / Isolation Forest / PDF comme déjà faits

---

*Document interne équipe — Concours Défi IA · Défi 2 · Prototype INSTAD Data Quality AI*
