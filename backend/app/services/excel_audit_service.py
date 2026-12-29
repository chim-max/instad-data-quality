# Sources (idées reprises, aucun code copié) :
# - D. W. Barowy, E. D. Berger, B. Zorn, « ExceLint: automatically finding spreadsheet formula errors »,
#   OOPSLA 2018 : une formule qui rompt la régularité de ses voisines est suspecte.
# - Microsoft Excel, règles de vérification des erreurs « Formulas inconsistent with other formulas in
#   the region » et « Formulas which omit cells in a region » :
#   https://support.microsoft.com/en-us/excel/detect-formula-errors-in-excel
#   https://learn.microsoft.com/office/vba/api/excel.errorcheckingoptions.inconsistentformula
# - EuSpRIG (European Spreadsheet Risks Interest Group), travaux sur la fréquence des erreurs de
#   tableur, par ex. « Anatomy of a Spreadsheet Failure, Analysing the EuSpRIG Horror Story Corpus »,
#   https://arxiv.org/pdf/2609.31815
# Les seuils (au moins 3 formules, 75 % de formules, forme de référence partagée par 60 %) sont nos
# propres choix : ils ne viennent pas de ces sources.

"""Contrôles Excel sans profil de règles : formules, ligne TOTAL, feuille récapitulative, erreurs Excel.

Lecture seule de l'original : les formules sont lues comme du TEXTE (openpyxl, lecture seule) et
comparées sous forme relative. Elles ne sont jamais calculées, exécutées ni suivies : pas de lien
externe ouvert, pas de DDE, pas de feuille d'un autre classeur lue.

Calculé une fois, à la lecture de la feuille ; rangé dans la description de la lecture
(`structure["excel_audit"]`). Les constats « à vérifier » baissent la dimension Cohérence du score
(dans ses 20 points), sauf ceux qui relèvent d'une autre dimension (`dimension_of`) : types, formats et
erreurs Excel → Validité ; doublons et lignes répétées → Unicité ; date loin des autres → Plausibilité.
Les erreurs Excel restent des « erreurs certaines ».

Limites : au-delà de MAX_FORMULA_TEXTS formules par feuille, le contrôle des formules n'est pas fait
(seules les erreurs Excel et les formules sans résultat enregistré sont comptées) ; au plus
MAX_FINDINGS constats sont gardés par feuille.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

import pandas as pd

from app.services import relations_service as relations
from app.services.anomaly_service import DetectedAnomaly
from app.services.suggestion_service import make_suggestion
from app.services.structure_service import SheetScan, TableGuess, _column_letter, _is_empty, _Row

MAX_FINDINGS = 300
# Colonne « de formules » : au moins 3 formules, et au moins 75 % des cellules remplies sont des formules.
MIN_FORMULAS = 3
FORMULA_SHARE = 0.75
# Forme de référence : partagée par au moins 60 % des formules de la colonne.
REFERENCE_SHARE = 0.60
# Feuille récapitulative : au moins 3 formules, et au moins la moitié renvoient à d'autres feuilles.
SUMMARY_SHARE = 0.5

EXCEL_ERRORS = {"#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#GETTING_DATA", "#SPILL!", "#CALC!"}

# Catégories (liste F) et synthèse.
FORMULA_MISMATCH = "formula_mismatch"
FORMULA_TYPED = "formula_typed"
TOTAL_CHECK = "total_check"
SUMMARY_CHECK = "summary_check"
EXCEL_ERROR = "excel_error"
TYPE_MISMATCH = "type_mismatch"
FORMAT_MINORITY = "format_minority"
SIGN_UNEXPECTED = "sign_unexpected"
DUPLICATE_VALUE = "duplicate_value"
ROW_REPEATED = "row_repeated"
SPELLING_VARIANT = "spelling_variant"
DATE_ORDER = "date_order"
DATE_FAR = "date_far"
CONDITIONAL_EMPTY = "conditional_empty"
ISOLATED_ROW = "isolated_row"
AMOUNT_ORDER = "amount_order"
IMPOSSIBLE_DATE = "impossible_date"
SUMMARY_CATEGORY = "excel_audit_summary"
AUDIT_CATEGORIES = {
    FORMULA_MISMATCH, FORMULA_TYPED, TOTAL_CHECK, SUMMARY_CHECK, EXCEL_ERROR,
    TYPE_MISMATCH, FORMAT_MINORITY, SIGN_UNEXPECTED, DUPLICATE_VALUE, ROW_REPEATED, SPELLING_VARIANT,
    DATE_ORDER, DATE_FAR, CONDITIONAL_EMPTY, ISOLATED_ROW, AMOUNT_ORDER, IMPOSSIBLE_DATE,
}
# Constats certains (« erreur certaine ») ; tous les autres sont « à vérifier ».
CERTAIN_KINDS = {"erreur_excel", "date_impossible"}

KIND_LABELS = {
    "formule_differente": "formule différente du reste de la colonne",
    "nombre_saisi": "nombre saisi à la main dans une colonne de formules",
    "somme_incomplete": "somme du TOTAL qui ne couvre pas toutes les lignes",
    "somme_autre_colonne": "somme du TOTAL portant sur une autre colonne",
    "total_saisi": "total saisi à la main",
    "recap_saisi": "nombre saisi à la main dans le récapitulatif",
    "recap_meme_feuille": "deux lignes du récapitulatif renvoient à la même feuille",
    "erreur_excel": "erreur Excel affichée",
    "texte_type": "texte à la place d'un nombre ou d'une date",
    "nombre_en_texte": "nombre saisi en texte",
    "format_minoritaire": "format différent du reste de la colonne",
    "signe_inattendu": "zéro ou valeur négative inattendus",
    "valeur_en_double": "valeur en double dans une colonne presque unique",
    "ligne_repetee": "ligne identique à une autre",
    "variante_ecriture": "variante d'écriture",
    "faute_probable": "faute de frappe probable",
    "ordre_inhabituel": "ordre habituel de deux dates non respecté",
    "date_eloignee": "date loin des autres dates de la feuille",
    "vide_inattendu": "case vide alors qu'elle est d'habitude remplie",
    "rempli_inattendu": "case remplie alors qu'elle est d'habitude vide",
    "ligne_isolee": "ligne isolée",
    "montant_superieur": "ordre habituel de deux montants non respecté",
    "date_impossible": "date impossible saisie en texte",
}
KIND_CATEGORY = {
    "formule_differente": FORMULA_MISMATCH,
    "nombre_saisi": FORMULA_TYPED,
    "somme_incomplete": TOTAL_CHECK,
    "somme_autre_colonne": TOTAL_CHECK,
    "total_saisi": TOTAL_CHECK,
    "recap_saisi": SUMMARY_CHECK,
    "recap_meme_feuille": SUMMARY_CHECK,
    "erreur_excel": EXCEL_ERROR,
    "texte_type": TYPE_MISMATCH,
    "nombre_en_texte": TYPE_MISMATCH,
    "format_minoritaire": FORMAT_MINORITY,
    "signe_inattendu": SIGN_UNEXPECTED,
    "valeur_en_double": DUPLICATE_VALUE,
    "ligne_repetee": ROW_REPEATED,
    "variante_ecriture": SPELLING_VARIANT,
    "faute_probable": SPELLING_VARIANT,
    "ordre_inhabituel": DATE_ORDER,
    "date_eloignee": DATE_FAR,
    "vide_inattendu": CONDITIONAL_EMPTY,
    "rempli_inattendu": CONDITIONAL_EMPTY,
    "ligne_isolee": ISOLATED_ROW,
    "montant_superieur": AMOUNT_ORDER,
    "date_impossible": IMPOSSIBLE_DATE,
}

# Dimension du score où compte chaque constat ; les autres comptent dans la Cohérence.
VALIDITY_KINDS = {"erreur_excel", "texte_type", "nombre_en_texte", "format_minoritaire", "date_impossible"}
UNIQUENESS_KINDS = {"valeur_en_double", "ligne_repetee"}
PLAUSIBILITY_KINDS = {"date_eloignee"}


def dimension_of(kind: str | None) -> str:
    if kind in VALIDITY_KINDS:
        return "validity"
    if kind in UNIQUENESS_KINDS:
        return "uniqueness"
    if kind in PLAUSIBILITY_KINDS:
        return "plausibility"
    return "coherence"


# Texte des cartes, en français courant : comment le contrôle a été fait, ce que cela change, que faire.
KIND_TEXT = {
    "formule_differente": (
        "Formules de la colonne comparées sous forme relative (comme une recopie Excel) : celle-ci n'a pas la forme de la majorité.",
        "Le résultat de cette ligne n'est pas calculé comme les autres : totaux et écarts peuvent être faux.",
        "Ouvrir le fichier Excel, comparer avec la formule attendue, puis corriger la formule ou confirmer l'exception.",
    ),
    "nombre_saisi": (
        "Cellule saisie à la main dans une colonne où les autres cellules sont des formules.",
        "La valeur ne se met pas à jour quand les autres cellules de la ligne changent.",
        "Remplacer par la formule de la colonne, ou confirmer que la saisie est voulue.",
    ),
    "somme_incomplete": (
        "Plage de la formule de la ligne TOTAL comparée aux lignes de données.",
        "Le total ne compte pas toutes les lignes : il est faux.",
        "Étendre la plage de la somme à toutes les lignes de données.",
    ),
    "somme_autre_colonne": (
        "Colonne additionnée par la formule de la ligne TOTAL comparée à la colonne du total.",
        "Le total de cette colonne additionne une autre colonne.",
        "Corriger la colonne dans la formule du total.",
    ),
    "total_saisi": (
        "Ligne TOTAL : cellule saisie à la main au lieu d'une formule.",
        "Le total ne suit pas les lignes : toute correction d'une ligne le rend faux.",
        "Remplacer par une somme (=SOMME(…)) des lignes de données.",
    ),
    "recap_saisi": (
        "Récapitulatif : nombre saisi à la main parmi des formules qui renvoient aux autres feuilles.",
        "Ce chiffre ne suit pas la feuille qu'il résume : le récapitulatif peut être faux.",
        "Remplacer par la formule qui renvoie à la bonne feuille.",
    ),
    "recap_meme_feuille": (
        "Récapitulatif : feuille citée par chaque formule.",
        "Deux lignes affichent le chiffre de la même feuille : une feuille est comptée deux fois, une autre manque.",
        "Vérifier quelle ligne doit renvoyer à une autre feuille et corriger sa formule.",
    ),
    "erreur_excel": (
        "Valeur enregistrée dans la cellule : un code d'erreur Excel.",
        "La cellule n'a pas de valeur utilisable ; les calculs qui l'utilisent sont faux.",
        "Corriger dans Excel la formule ou la donnée qui provoque l'erreur.",
    ),
    "texte_type": (
        "Type des valeurs de la colonne, sur toutes les feuilles analysées : surtout des nombres ou des dates.",
        "Ce texte n'est ni additionné ni comparé : totaux, moyennes et délais l'ignorent.",
        "Saisir la valeur réelle, ou vider la cellule si elle est inconnue.",
    ),
    "nombre_en_texte": (
        "Type des valeurs de la colonne, sur toutes les feuilles analysées : surtout des nombres.",
        "Le nombre est enregistré comme du texte : il n'est pas additionné.",
        "Ressaisir la valeur comme un nombre.",
    ),
    "format_minoritaire": (
        "Forme des valeurs de la colonne (adresse IPv4, CVE, code) : plus de 90 % ont la même.",
        "Recherches, filtres et rapprochements sur cette colonne ne trouveront pas cette valeur.",
        "Corriger la valeur au format de la colonne d'après la source.",
    ),
    "signe_inattendu": (
        "Signe des nombres de la colonne : plus de 95 % sont positifs.",
        "S'il s'agit d'une erreur de saisie, ce zéro ou ce négatif fausse sommes et moyennes.",
        "Vérifier la valeur dans la source (avoir, remboursement ?), puis corriger ou confirmer.",
    ),
    "valeur_en_double": (
        "Colonne presque unique (au moins 90 % de valeurs distinctes) : même valeur, sans tenir compte de la casse, des espaces ni des accents.",
        "Le même enregistrement peut être compté deux fois dans les totaux.",
        "Comparer les lignes du groupe : supprimer la répétition ou corriger la valeur. L'original n'est pas en cause.",
    ),
    "ligne_repetee": (
        "Lignes comparées sur les colonnes nommées, cases vides ignorées.",
        "La même ligne est comptée plusieurs fois dans les totaux.",
        "Supprimer la répétition s'il s'agit d'une double saisie, ou confirmer. L'original n'est pas en cause.",
    ),
    "faute_probable": (
        "Colonne de catégories : une valeur rare comparée aux valeurs fréquentes, à une lettre près.",
        "Regroupements et comptages séparent deux écritures de la même valeur, si c'est une faute.",
        "Vérifier : deux noms réels peuvent ne différer que d'une lettre ; sinon corriger sur la forme fréquente.",
    ),
    "variante_ecriture": (
        "Valeurs de la colonne comparées sans casse, espaces, ponctuation ni accents.",
        "Regroupements et comptages séparent deux écritures de la même valeur.",
        "Uniformiser l'écriture sur la forme la plus fréquente.",
    ),
    "ordre_inhabituel": (
        "Deux colonnes de dates comparées sur toutes les feuilles analysées : la 1re vient presque toujours avant la 2de.",
        "Un délai calculé entre ces deux dates serait négatif ; une des deux dates est peut-être mal saisie (jour et mois inversés ?).",
        "Vérifier les deux dates dans la source et corriger celle qui est fausse.",
    ),
    "date_eloignee": (
        "Dates de la colonne sur cette feuille : presque toutes sont à moins de 3 mois de la date du milieu.",
        "Une année ou un mois mal saisi range la ligne dans la mauvaise période.",
        "Vérifier l'année et le mois dans la source.",
    ),
    "vide_inattendu": (
        "Règle apprise sur toutes les feuilles analysées : cette colonne est remplie quand l'autre colonne citée l'est (ou a cette valeur).",
        "Une information attendue manque : la ligne paraît incomplète.",
        "Compléter la case d'après la source, ou confirmer qu'elle doit rester vide.",
    ),
    "rempli_inattendu": (
        "Règle apprise sur toutes les feuilles analysées : cette colonne reste vide quand l'autre colonne citée a cette valeur.",
        "La case contredit l'autre colonne de la ligne : l'une des deux est peut-être fausse.",
        "Vérifier les deux cases dans la source, puis corriger ou confirmer.",
    ),
    "montant_superieur": (
        "Deux colonnes de montants comparées sur toutes les feuilles analysées : la 1re n'est presque jamais au-dessus de la 2de.",
        "Un paiement au-dessus du montant facturé (ou un cas semblable) fausse le reste à payer et les totaux.",
        "Vérifier les deux montants dans la source (trop-perçu, avoir ?), puis corriger ou confirmer.",
    ),
    "date_impossible": (
        "Date saisie en texte, lue jour d'abord : ce jour n'existe pas dans ce mois.",
        "La date n'est pas utilisable : délais, tris et filtres par période l'ignorent ou la placent mal.",
        "Corriger la date d'après la source.",
    ),
    "ligne_isolee": (
        "Ligne du tableau avec une seule cellule remplie.",
        "Saisie égarée ou ligne commencée puis abandonnée : ses autres cases ne sont pas comptées comme manquantes.",
        "Supprimer la ligne si c'est une saisie égarée, ou la compléter.",
    ),
}


def _upper_first(text: str) -> str:
    return text[:1].upper() + text[1:]


# ---------------------------------------------------------------------------- forme relative

_STRING_RE = re.compile(r'"(?:[^"]|"")*"')
_SHEET_RE = re.compile(r"(?:'((?:[^']|'')+)'|([\w.]+))!")
_REF_RE = re.compile(r"(?<![\w.$\"'«])(\$?)([A-Z]{1,3})(\$?)(\d{1,7})(?![\w(!])")
_TOKEN_RE = re.compile(r"«([rR])(-?\d+),([cC])(-?\d+)»")
_RANGE_RE = re.compile(r"(?<![\w.!'])\$?([A-Z]{1,3})\$?(\d{1,7}):\$?([A-Z]{1,3})\$?(\d{1,7})(?![\w(])")


def _col_number(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def _parts(formula: str) -> list[tuple[bool, str]]:
    """(est une chaîne entre guillemets, texte) : les chaînes ne sont jamais réécrites."""
    out: list[tuple[bool, str]] = []
    last = 0
    for m in _STRING_RE.finditer(formula):
        out.append((False, formula[last : m.start()]))
        out.append((True, m.group(0)))
        last = m.end()
    out.append((False, formula[last:]))
    return out


def _clean(formula: str) -> str:
    """Sans « = » / « + » de tête, sans espaces, en majuscules (hors chaînes)."""
    body = formula.strip().lstrip("=").lstrip("+")
    return "".join(text if quoted else re.sub(r"\s+", "", text).upper() for quoted, text in _parts(body))


def sheets_referenced(formula: str, own: str | None = None) -> set[str]:
    names: set[str] = set()
    for quoted, text in _parts(formula):
        if quoted:
            continue
        for m in _SHEET_RE.finditer(text):
            name = (m.group(1) or "").replace("''", "'") or m.group(2)
            if name and name != own:
                names.add(name)
    return names


def relative_form(formula: str, row: int, col: int, mask_sheets: bool = False) -> str:
    """Forme relative d'une formule écrite en (row, col) : =E7-F7 en G7 et =E8-F8 en G8 sont égales.

    `mask_sheets` : le nom des feuilles citées est remplacé par « F » (récapitulatif : une ligne par feuille).
    """
    pieces: list[str] = []
    for quoted, text in _parts(_clean(formula)):
        if quoted:
            pieces.append(text)
            continue
        if mask_sheets:
            text = _SHEET_RE.sub("«F»!", text)

        def sub(m: re.Match) -> str:
            c_abs, letters, r_abs, digits = m.groups()
            r, c = int(digits), _col_number(letters)
            rp = f"R{r}" if r_abs else f"r{r - row}"
            cp = f"C{c}" if c_abs else f"c{c - col}"
            return f"«{rp},{cp}»"

        pieces.append(_REF_RE.sub(sub, text))
    return "".join(pieces)


def formula_at(rel: str, row: int, col: int) -> str:
    """Formule attendue en (row, col) à partir d'une forme relative (pour l'affichage)."""

    def sub(m: re.Match) -> str:
        rk, rv, ck, cv = m.groups()
        r = int(rv) if rk == "R" else row + int(rv)
        c = int(cv) if ck == "C" else col + int(cv)
        if r < 1 or c < 0:
            return "#REF!"
        return f"{'$' if ck == 'C' else ''}{_column_letter(c)}{'$' if rk == 'R' else ''}{r}"

    return "=" + _TOKEN_RE.sub(sub, rel).replace("«F»!", "…!")


# ---------------------------------------------------------------------------- contrôle d'une feuille


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _show(value: Any) -> str:
    if _is_number(value):
        return format(value, ".15g").replace(".", ",")
    return str(value)[:80]


def _real_rows(rows: list[_Row]) -> list[_Row]:
    """Lignes de données « réelles » : au moins 2 cellules remplies ou formules (pas une ligne « S » isolée)."""
    return [r for r in rows if sum(1 for i, v in enumerate(r.values) if not _is_empty(v) or r.formulas[i]) >= 2]


def workbook_context(source, choices: list[dict[str, Any]], max_rows: int, max_cols: int) -> dict[str, dict]:
    """Résumé des feuilles choisies d'un classeur (une lecture seule de l'original), pour les contrôles
    entre feuilles (doublons, lignes répétées) et les décisions « colonne » prises sur tout le classeur."""
    from app.services.excel_values_service import digest
    from app.services.structure_service import build_table, iter_scans

    headers = {c["name"]: c.get("header_row") for c in choices}
    out: dict[str, dict] = {}
    for scan in iter_scans(source, max_rows, max_cols, only=set(headers)):
        guess = scan.guess
        wanted = headers.get(scan.name)
        if wanted is not None:
            pos = next((k for k, r in enumerate(scan.rows) if r.number == wanted and not r.is_blank()), None)
            guess = build_table(scan.rows, pos, "haute") if pos is not None else None
        if guess is not None and guess.data and len(guess.columns) >= 2:
            out[scan.name] = digest(scan, guess)
    return out


def audit_sheet(scan: SheetScan, guess: TableGuess, context: dict[str, dict] | None = None) -> dict[str, Any]:
    """Constats d'une feuille. Positions (`row`) = numéro de ligne dans la copie de travail (0 = 1re).

    `context` : résumé des autres feuilles du classeur (workbook_context), None pour un fichier seul."""
    from app.services.excel_values_service import audit_values, digest

    rows = guess.source_rows
    findings: list[dict[str, Any]] = []
    uncached: dict[str, list[int]] = {}
    formula_columns: list[str] = []
    name = scan.name

    def add(kind: str, column: str | None, sheet_col: int, excel_row: int, pos: int | None, **info: Any) -> None:
        if len(findings) < MAX_FINDINGS:
            findings.append(
                {"kind": kind, "column": column, "excel_column": _column_letter(sheet_col) if column is not None else None,
                 "excel_row": excel_row, "row": pos, **info}
            )

    # 4. Erreurs Excel et 5. formules sans résultat enregistré (cellules du tableau).
    for k, i in enumerate(guess.column_indices):
        column = guess.columns[k]
        for pos, r in enumerate(rows):
            value = r.values[i] if i < len(r.values) else None
            is_f = i < len(r.formulas) and r.formulas[i]
            if isinstance(value, str) and value.strip().upper() in EXCEL_ERRORS:
                add("erreur_excel", column, i, r.number, pos, value=value.strip(), formula=r.text(i))
            elif is_f and _is_empty(value):
                uncached.setdefault(column, []).append(pos)
    uncached_count = sum(len(v) for v in uncached.values())

    skipped = None
    if scan.formulas_truncated:
        skipped = "feuille trop grande : contrôle des formules non fait (seules les erreurs Excel sont signalées)"
    else:
        formula_cells = [(r, i) for r in rows for i in guess.column_indices if r.text(i)]
        cross = sum(1 for r, i in formula_cells if sheets_referenced(r.text(i) or "", name))
        summary = len(formula_cells) >= MIN_FORMULAS and cross >= SUMMARY_SHARE * len(formula_cells)
        for k, i in enumerate(guess.column_indices):
            if _audit_column(guess.columns[k], i, rows, summary, name, add):
                formula_columns.append(guess.columns[k])
        _audit_total(scan, guess, add)
    # 6 à 11. Types, formats, signes, doublons, lignes répétées, variantes (valeurs brutes de l'original).
    others = [d for name_, d in (context or {}).items() if name_ != name]
    order = list(context) if context and name in context else [name]
    values = audit_values(digest(scan, guess), others, add, order)
    return {
        "version": 3,
        "findings": findings,
        "uncached": uncached,
        "na_text": values["na_text"],
        "expected_empty": values["expected_empty"],
        "learned": values["learned"] | {"formula_columns": len(formula_columns), "total_row": _has_total(scan, guess)},
        "uncached_count": uncached_count,
        "summary_sheet": bool(skipped is None and summary),
        "formula_columns": formula_columns,
        "skipped": skipped,
        # Position dans le tableau → ligne Excel (séries [position, ligne, longueur]) ; colonne → lettre.
        "row_runs": _row_runs([r.number for r in rows]),
        "column_letters": {str(c): _column_letter(i) for c, i in zip(guess.columns, guess.column_indices)},
    }


def _row_runs(numbers: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for pos, n in enumerate(numbers):
        if runs and runs[-1][1] + runs[-1][2] == n and runs[-1][0] + runs[-1][2] == pos:
            runs[-1][2] += 1
        else:
            runs.append([pos, n, 1])
    return runs


def excel_row_of(structure: dict[str, Any] | None, pos: int) -> int | None:
    """Numéro de ligne Excel d'une position du tableau (None : CSV / SAV, ou analyse antérieure)."""
    for start, number, length in (_audit(structure) or {}).get("row_runs") or []:
        if start <= pos < start + length:
            return number + pos - start
    return None


def place_profile_cards(anomalies: list[DetectedAnomaly], structure: dict[str, Any] | None) -> None:
    """Cartes ligne d'un profil de règles : numérotation Excel, comme les autres cartes du contrôle Excel."""
    audit = _audit(structure)
    if audit is None or not audit.get("row_runs"):
        return
    letters = audit.get("column_letters") or {}
    for a in anomalies:
        if a.row_index is None or not (a.method or "").startswith("profil_"):
            continue
        row = excel_row_of(structure, int(a.row_index))
        if row is None:
            continue
        a.extra = {**(a.extra or {}), "excel_row": row}
        if letters.get(str(a.column_name)):
            a.extra["excel_column"] = letters[str(a.column_name)]
        prefix = f"Ligne {int(a.row_index) + 1} — "
        if a.explanation.startswith(prefix):
            a.explanation = f"Ligne Excel {row} — " + a.explanation[len(prefix):]


def _audit_column(column: str, i: int, rows: list[_Row], summary: bool, own: str, add) -> bool:
    """1. Formules d'une colonne comparées sous forme relative ; 3. récapitulatif. Vrai si colonne de formules."""
    forms: list[tuple[int, _Row, str]] = []
    typed: list[tuple[int, _Row, Any]] = []
    for pos, r in enumerate(rows):
        text = r.text(i)
        if text:
            forms.append((pos, r, relative_form(text, r.number, i, mask_sheets=summary)))
        elif i < len(r.values) and not (i < len(r.formulas) and r.formulas[i]) and _is_number(r.values[i]):
            typed.append((pos, r, r.values[i]))
    if len(forms) < MIN_FORMULAS or len(forms) / (len(forms) + len(typed)) < FORMULA_SHARE:
        return False
    cross = summary and sum(1 for _, r, _ in forms if sheets_referenced(r.text(i) or "", own)) >= SUMMARY_SHARE * len(forms)
    reference, count = Counter(rel for _, _, rel in forms).most_common(1)[0]
    clear = count >= 2 and count >= REFERENCE_SHARE * len(forms)
    for pos, r, value in typed:
        if cross:
            add("recap_saisi", column, i, r.number, pos, value=_show(value),
                reason="nombre saisi à la main parmi des formules qui renvoient aux autres feuilles")
        else:
            # Formule de la colonne à remettre (texte seulement, jamais évaluée) ; la valeur est calculée à part.
            add("nombre_saisi", column, i, r.number, pos, value=_show(value),
                reason="il ne se met pas à jour quand les autres cellules changent",
                **({"expected": formula_at(reference, r.number, i)} if clear else {}))
    if clear:
        for pos, r, rel in forms:
            if rel != reference:
                expected = formula_at(reference, r.number, i)
                add("formule_differente", column, i, r.number, pos, value=_show(r.values[i]) if i < len(r.values) and not _is_empty(r.values[i]) else None,
                    formula=r.text(i), expected=expected, reason=f"{count} formule(s) sur {len(forms)} ont une autre forme",
                    suggestion=make_suggestion(
                        expected, f"forme de {count} formule(s) sur {len(forms)} de la colonne ; à recopier dans Excel",
                        "formule_attendue", applicable=False))
    if cross:
        # Deux lignes (ou plus) qui renvoient à la même feuille : toutes sont signalées (on ne sait pas laquelle est fausse).
        by_target: dict[str, list[tuple[int, _Row]]] = {}
        for pos, r, _ in forms:
            targets = sheets_referenced(r.text(i) or "", own)
            if len(targets) == 1:
                by_target.setdefault(next(iter(targets)), []).append((pos, r))
        for target, hits in by_target.items():
            if len(hits) < 2:
                continue
            for pos, r in hits:
                others = ", ".join(str(o.number) for _, o in hits if o is not r)
                add("recap_meme_feuille", column, i, r.number, pos, formula=r.text(i), sheet=target,
                    reason=f"la ligne Excel {others} renvoie aussi à la feuille « {target} »")
    return True


def _full_range(letter: str, numbers: set[int]) -> str | None:
    """« =SUM(E5:E40) » quand les lignes de données se suivent sans trou ; sinon None (plage incertaine)."""
    lo, hi = min(numbers), max(numbers)
    if hi - lo + 1 != len(numbers):
        return None
    return f"=SUM({letter}{lo}:{letter}{hi})"


def _has_total(scan: SheetScan, guess: TableGuess) -> bool:
    return any(not r.is_blank() and r.is_total() for r in scan.rows[guess.header_pos + 1 :])


def _audit_total(scan: SheetScan, guess: TableGuess, add) -> None:
    """2. Ligne TOTAL : la somme couvre-t-elle les lignes de données ? Total saisi à la main ?"""
    total = next((r for r in scan.rows[guess.header_pos + 1 :] if not r.is_blank() and r.is_total()), None)
    if total is None:
        return
    real = _real_rows(guess.source_rows)
    for k, i in enumerate(guess.column_indices):
        column = guess.columns[k]
        numbers = {r.number for r in real if i < len(r.values) and _is_number(r.values[i])}
        # Une formule du tableau produit une valeur que le total doit prendre, même sans résultat enregistré.
        numbers |= {r.number for r in real if r.text(i)}
        if len(numbers) < 2:
            continue  # colonne non numérique (libellés, dates…) : pas de total attendu
        text = total.text(i)
        value = total.values[i] if i < len(total.values) else None
        letter = _column_letter(i)
        if text:
            if sheets_referenced(text):
                continue  # renvoie à une autre feuille : non contrôlé
            covered: set[int] = set()
            other: set[str] = set()
            for quoted, part in _parts(_clean(text)):
                if quoted:
                    continue
                for m in _RANGE_RE.finditer(part):
                    c1, r1, c2, r2 = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
                    if c1 == c2 == letter:
                        covered.update(range(min(r1, r2), max(r1, r2) + 1))
                    else:
                        other.update({c1, c2} - {letter})
                for m in _REF_RE.finditer(_RANGE_RE.sub("", part)):
                    if m.group(2) == letter:
                        covered.add(int(m.group(4)))
                    else:
                        other.add(m.group(2))
            if not covered and other:
                add("somme_autre_colonne", column, i, total.number, None, formula=text,
                    reason=f"la formule porte sur la colonne {', '.join(sorted(other))}, pas sur {letter}")
                continue
            missing = sorted(numbers - covered)
            if covered and missing:
                full = _full_range(letter, numbers)
                single = re.fullmatch(rf"=\s*SUM\(\s*\$?{letter}\$?\d+\s*:\s*\$?{letter}\$?\d+\s*\)\s*", text, re.IGNORECASE)
                add("somme_incomplete", column, i, total.number, None, formula=text,
                    missing_rows=missing[:20],
                    reason="la formule ne prend pas les lignes Excel " + ", ".join(str(n) for n in missing[:10])
                    + (" …" if len(missing) > 10 else ""),
                    **({"suggestion": make_suggestion(
                        full, f"toutes les lignes de données ({len(numbers)}, lignes Excel {min(numbers)} à "
                        f"{max(numbers)}) ; SOMME dans Excel en français ; à recopier dans Excel",
                        "plage_total", applicable=False)} if full and single else {}))
        elif _is_number(value):
            values = [r.values[i] for r in real if i < len(r.values) and _is_number(r.values[i])]
            total_sum = _show(round(sum(values), 6))
            full = _full_range(letter, numbers)
            # Somme certaine seulement si chaque ligne a une valeur enregistrée (formule sans résultat : non).
            certain = len(values) == len(numbers)
            add("total_saisi", column, i, total.number, None, value=_show(value),
                reason=f"saisi à la main ; somme des lignes : {total_sum}",
                **({"suggestion": make_suggestion(
                    full or total_sum,
                    f"somme des {len(values)} lignes de données : {total_sum}"
                    + (" ; formule à mettre pour qu'elle se mette à jour (SOMME en français)" if full else "")
                    + " ; à recopier dans Excel",
                    "plage_total" if full else "somme_lignes", applicable=False)} if certain else {}))


# ---------------------------------------------------------------------------- anomalies et score


def _audit(structure: dict[str, Any] | None) -> dict[str, Any] | None:
    audit = (structure or {}).get("excel_audit")
    return audit if isinstance(audit, dict) else None


def has_audit(structure: dict[str, Any] | None) -> bool:
    """Vrai pour une feuille Excel lue avec les contrôles Excel (faux pour CSV / SAV)."""
    return _audit(structure) is not None


def _explain(f: dict[str, Any]) -> str:
    if f["kind"] == "ligne_repetee":
        return f"Ligne Excel {f['excel_row']} : {f.get('reason')}. À vérifier."
    where = f"ligne Excel {f['excel_row']}, colonne {f['excel_column']}"
    col = f" (« {f['column']} »)" if f.get("column") else ""
    kind = f["kind"]
    if kind == "erreur_excel":
        return f"La cellule {where}{col} affiche l'erreur Excel {f.get('value')}. Erreur certaine."
    if kind == "date_impossible":
        return f"{_upper_first(where)}{col} : date impossible ({f.get('value')}) — {f.get('reason')}. Erreur certaine."
    if kind == "formule_differente":
        return (f"{_upper_first(where)}{col} : formule différente du reste de la colonne. Ici : {f.get('formula')} ; "
                f"attendu : {f.get('expected')} ({f.get('reason')}). À vérifier.")
    if kind in {"somme_incomplete", "somme_autre_colonne"}:
        return f"Ligne TOTAL ({where}){col} : {f.get('formula')} — {f.get('reason')}. À vérifier."
    if kind == "total_saisi":
        return f"Ligne TOTAL ({where}){col} : total {f.get('value')} {f.get('reason')}. À vérifier."
    if kind == "recap_meme_feuille":
        return f"Récapitulatif, {where}{col} : {f.get('formula')} — {f.get('reason')}. À vérifier."
    label = KIND_LABELS.get(kind, kind)
    value = f" ({f.get('value')})" if f.get("value") is not None else ""
    return f"{_upper_first(where)}{col} : {label}{value} — {f.get('reason')}. À vérifier."


def covered_by_profile(anomalies: list[DetectedAnomaly]) -> dict[str, Any] | None:
    """Ce qu'un profil de règles juge déjà (cellules, paires de colonnes, colonnes « requis / vide »)."""
    summary = next((a for a in anomalies if a.category == "profile_summary"), None)
    return ((summary.extra or {}).get("covered") or None) if summary is not None else None


def drop_covered_missing(anomalies: list[DetectedAnomaly], covered: dict[str, Any] | None) -> list[DetectedAnomaly]:
    """Une cellule jugée par une règle du profil n'a pas de seconde carte « valeur manquante »."""
    cells = {(int(x[0]), str(x[1])) for x in (covered or {}).get("cells") or []}
    if not cells:
        return anomalies
    return [a for a in anomalies
            if not (a.category == "missing" and a.row_index is not None and (int(a.row_index), str(a.column_name)) in cells)]


def drop_covered_outliers(anomalies: list[DetectedAnomaly], covered: dict[str, Any] | None) -> list[DetectedAnomaly]:
    """Une cellule jugée par une règle du profil n'a pas de seconde carte « valeur atypique » (IQR) ; la carte de
    colonne IQR perd ces lignes. Isolation Forest (ligne entière) n'est pas touché."""
    cells = {(int(x[0]), str(x[1])) for x in (covered or {}).get("cells") or []}
    if not cells:
        return anomalies
    dropped: dict[str, set[int]] = {}
    kept: list[DetectedAnomaly] = []
    for a in anomalies:
        if a.category == "outlier_iqr" and a.row_index is not None and (int(a.row_index), str(a.column_name)) in cells:
            dropped.setdefault(str(a.column_name), set()).add(int(a.row_index))
            continue
        kept.append(a)
    out: list[DetectedAnomaly] = []
    for a in kept:
        gone = dropped.get(str(a.column_name)) if a.category == "outlier_iqr" and a.row_index is None else None
        if gone:
            extra = dict(a.extra or {})
            extra["invalid_count"] = max(0, int(extra.get("invalid_count") or 0) - len(gone))
            for key in ("row_indices", "all_row_indices"):
                if isinstance(extra.get(key), list):
                    extra[key] = [r for r in extra[key] if r is None or int(r) not in gone]
            if extra["invalid_count"] == 0:
                continue  # plus rien d'atypique dans la colonne
            a.extra = extra
            a.explanation = f"{a.explanation} Dont {len(gone)} ligne(s) déjà signalée(s) par une règle du profil."
        out.append(a)
    return out


def _typed_value_suggestion(df: pd.DataFrame, column: str, pos: int, typed: set[int], f: dict[str, Any],
                            frames: dict[str, Any]) -> dict[str, Any] | None:
    """Nombre saisi à la main dans une colonne de formules : valeur donnée par le calcul vrai sur toutes les autres
    lignes (valeurs enregistrées par Excel, aucune formule évaluée). Valeur déjà juste : la formule à remettre."""
    if "num" not in frames:
        data = df.copy()
        data.columns = [str(c) for c in data.columns]
        frames["num"], frames["dates"] = relations.numeric_frame(data), relations.date_frame(data)
    num, dates = frames["num"], frames["dates"]
    expected = f.get("expected")
    hit = None
    if column in num.columns and pos in num.index:
        key = (column, frozenset(typed))
        if key not in frames:
            frames[key] = relations.learn(column, num, dates, exclude=typed)
        hit = relations.value_at(pos, column, frames[key], num, dates)
    formula = f" ; formule de la colonne à remettre dans Excel : {expected}" if expected else ""
    if hit:
        shown, rel = hit
        current = pd.to_numeric(pd.Series([df[column].iloc[pos] if column in df.columns else None]), errors="coerce")[0]
        if pd.isna(current) or abs(float(current) - float(shown)) > 0.011:
            return make_suggestion(
                shown, f"« {column} » = {rel.label} sur les {rel.support} autres lignes (valeurs enregistrées par Excel)"
                + formula, "valeur_calculee")
    if expected and hit:
        return make_suggestion(expected, "la valeur est juste mais saisie à la main ; remettre la formule de la "
                               "colonne pour qu'elle se mette à jour ; à recopier dans Excel", "formule_attendue",
                               applicable=False)
    return None


def detect(structure: dict[str, Any] | None, df: pd.DataFrame, covered: dict[str, Any] | None = None) -> list[DetectedAnomaly]:
    """Anomalies du contrôle Excel (rien pour CSV / SAV ou une analyse antérieure).

    `covered` : ce qu'un profil de règles juge déjà (covered_by_profile) ; la règle du profil l'emporte :
    pas de carte Excel sur la même cellule, ni d'ordre appris sur la même paire de colonnes, ni de vide
    conditionnel appris sur une colonne qu'une règle « requis / vide » du profil juge."""
    audit = _audit(structure)
    if audit is None:
        return []
    # Cellule jugée par le profil : seul un constat de même nature est retiré (une règle de valeur retire les
    # constats de validité ; une règle de cohérence, ceux de cohérence et de plausibilité). Un « N/A » saisi
    # dans une date garde sa carte « texte à la place d'une date ».
    cells: dict[str, set[tuple[int, str]]] = {"validity": set(), "coherence": set()}
    for x in (covered or {}).get("cells") or []:
        cells[str(x[2]) if len(x) > 2 and str(x[2]) in cells else "coherence"].add((int(x[0]), str(x[1])))
    pairs = {frozenset(p) for p in (covered or {}).get("pairs") or []}
    targets = {str(t) for t in (covered or {}).get("targets") or []}
    results: list[DetectedAnomaly] = []
    items: list[tuple[str, int | None, str | None, list | None]] = []
    by_kind: Counter = Counter()
    # Lignes déjà signalées comme doublons exacts (toutes colonnes) : pas de seconde carte « ligne répétée ».
    exact = set(df.index[df.duplicated(keep=False)].tolist()) if len(df) else set()
    typed_rows: dict[str, set[int]] = {}
    for f in audit.get("findings") or []:
        # Lignes à ne pas apprendre : nombre saisi et formule différente (leur valeur enregistrée n'est pas sûre).
        if f.get("kind") in {"nombre_saisi", "formule_differente"} and f.get("row") is not None:
            typed_rows.setdefault(str(f.get("column")), set()).add(int(f["row"]))
    frames: dict[str, Any] = {}
    for f in audit.get("findings") or []:
        kind = f.get("kind")
        category = KIND_CATEGORY.get(kind)
        if category is None:
            continue
        pos = f.get("row")
        if pos is not None and not (0 <= int(pos) < len(df)):
            continue
        if kind == "ligne_repetee" and not f.get("other_sheet") and all(
            int(p) in exact for p in (f.get("repeated_rows") or [pos]) if p is not None
        ):
            continue  # groupe déjà signalé comme doublons exacts (toutes colonnes)
        column = f.get("column") if f.get("column") in {str(c) for c in df.columns} else None
        if kind != "erreur_excel" and (
            (pos is not None and dimension_of(kind) != "uniqueness"
             and (int(pos), str(column)) in cells["validity" if dimension_of(kind) == "validity" else "coherence"])
            or (kind in {"ordre_inhabituel", "montant_superieur"} and frozenset(f.get("pair") or []) in pairs)
            or (kind in {"vide_inattendu", "rempli_inattendu"} and str(column) in targets)
        ):
            continue  # jugé par une règle du profil
        certain = kind in CERTAIN_KINDS
        by_kind[kind] += 1
        items.append((kind, pos, column, f.get("repeated_rows")))
        value = f.get("value") if f.get("value") is not None else f.get("formula")
        suggestion = f.get("suggestion")
        if kind == "nombre_saisi" and pos is not None and column is not None:
            suggestion = _typed_value_suggestion(df, column, int(pos), typed_rows.get(column, set()), f, frames)
        if suggestion:
            f = {**f, "suggestion": suggestion}
        results.append(
            DetectedAnomaly(
                category=category,
                severity="error" if certain else "to_verify",
                column_name=column,
                row_index=int(pos) if pos is not None else None,
                current_value=str(value) if value is not None else None,
                explanation=_explain(f) + (
                    f" Suggestion à vérifier : « {suggestion['value']} » ({suggestion['basis']})." if suggestion else ""
                ),
                proposed_action="correct" if certain else "verify",
                method=f"excel_{kind}",
                extra={k: f[k] for k in ("excel_row", "excel_column", "formula", "expected", "reason", "sheet",
                                         "missing_rows", "kind", "other_sheet", "group", "repeated_rows", "pair",
                                         "suggestion")
                       if f.get(k) is not None}
                | {"outside_table": pos is None, "dimension": dimension_of(kind)}
                | dict(zip(("check", "impact", "action"), KIND_TEXT.get(kind, ("", "", "")))),
            )
        )
    count = int(audit.get("uncached_count") or 0)
    expected = sum(len(v) for v in (audit.get("expected_empty") or {}).values())
    learned = audit.get("learned") or {}
    if results or count or audit.get("skipped") or expected or "learned" in audit:
        results.append(
            DetectedAnomaly(
                category=SUMMARY_CATEGORY,
                severity="to_verify",
                explanation=summary_text(by_kind, count, audit.get("skipped"), expected),
                proposed_action="verify",
                method="excel_audit",
                extra=tally_extra(tally(items, len(df), exact))
                | {
                    "by_kind": dict(by_kind),
                    "uncached_formulas": count,
                    "expected_empty": expected,
                    "summary_sheet": bool(audit.get("summary_sheet")),
                    "skipped": audit.get("skipped"),
                    # Cellules des colonnes où un type ou un format dominant a été appris, + erreurs Excel.
                    "checked_cells": int(learned.get("validity_checked") or 0),
                    "learned": learned,
                },
            )
        )
    return results


def tally(items, df_len: int, exact: set[int]) -> dict[str, Any]:
    """Constats ouverts répartis par dimension. `items` : (genre, position, colonne, lignes répétées)."""
    out: dict[str, Any] = {"coherence": set(), "outside": 0, "validity": set(), "uniqueness": set(), "plausibility": set()}
    for kind, pos, column, repeated in items:
        dim = dimension_of(kind)
        if pos is None:
            out["outside"] += 1  # ligne TOTAL hors du tableau : cohérence
        elif dim == "validity":
            out["validity"].add((int(pos), column or ""))
        elif dim == "uniqueness":
            # Doublons : seules les lignes répétées comptent, jamais l'original ; les doublons exacts sont déjà
            # comptés par l'unicité habituelle.
            out["uniqueness"].update(
                int(p) for p in (repeated or [pos]) if p is not None and 0 <= int(p) < df_len and int(p) not in exact
            )
        elif dim == "plausibility":
            out["plausibility"].add(int(pos))
        else:
            out["coherence"].add(int(pos))
    return out


def tally_extra(t: dict[str, Any]) -> dict[str, Any]:
    return {
        "flagged_rows": sorted(t["coherence"]),
        "outside_findings": t["outside"],
        "validity_cells": len(t["validity"]),
        "uniqueness_rows": sorted(t["uniqueness"]),
        "plausibility_rows": sorted(t["plausibility"]),
    }


def summary_text(by_kind: Counter | dict, uncached: int, skipped: str | None, expected: int = 0) -> str:
    parts = [f"{KIND_LABELS.get(k, k)} : {n}" for k, n in sorted(by_kind.items())]
    text = "Contrôles Excel : " + ("; ".join(parts) if parts else "aucun constat") + "."
    if expected:
        text += f" {expected} case(s) vide(s) attendue(s) (vide conditionnel ou ligne isolée), non comptée(s) comme manquante(s)."
    if uncached:
        text += f" {uncached} formule(s) sans résultat enregistré (non comptées comme valeurs manquantes)."
    if skipped:
        text += f" {skipped[0].upper()}{skipped[1:]}."
    return text


def uncached_exempt(structure: dict[str, Any] | None) -> dict[str, pd.Series]:
    """{colonne: masque} des formules sans résultat enregistré : pas des valeurs manquantes."""
    audit = _audit(structure)
    if audit is None:
        return {}
    out: dict[str, pd.Series] = {}
    # Formules sans résultat enregistré, textes saisis que pandas lit comme vides (« N/A », « #N/A »…)
    # et vides attendus (vide conditionnel appris, autres cases d'une ligne isolée).
    for key in ("uncached", "na_text", "expected_empty"):
        for column, positions in (audit.get(key) or {}).items():
            if positions:
                mask = pd.Series(True, index=pd.Index(sorted({int(p) for p in positions})))
                out = merge_exempt(out, {str(column): mask})
    return out


def outlier_excluded(structure: dict[str, Any] | None) -> list[str]:
    """Colonnes surtout faites de formules (au moins 75 %) : pas de contrôle des valeurs atypiques. Une valeur
    calculée suit les autres colonnes de la ligne ; c'est la formule qui est contrôlée."""
    audit = _audit(structure)
    if audit is None:
        return []
    return [str(c) for c in audit.get("formula_columns") or []]


def merge_exempt(*parts: dict[str, pd.Series]) -> dict[str, pd.Series]:
    merged: dict[str, pd.Series] = {}
    for part in parts:
        for column, mask in part.items():
            if column in merged:
                index = merged[column].index.union(mask.index)
                merged[column] = merged[column].reindex(index, fill_value=False).astype(bool) | mask.reindex(
                    index, fill_value=False
                ).astype(bool)
            else:
                merged[column] = mask
    return merged


def _summary_extra(anomalies: list[DetectedAnomaly]) -> dict[str, Any] | None:
    summary = next((a for a in anomalies if a.category == SUMMARY_CATEGORY), None)
    return (summary.extra or {}) if summary is not None else None


def _kinds_text(extra: dict[str, Any], dim: str) -> str:
    kinds = {k: n for k, n in (extra.get("by_kind") or {}).items() if dimension_of(k) == dim}
    return "; ".join(f"{KIND_LABELS.get(k, k)} : {n}" for k, n in sorted(kinds.items()))


def coherence_penalty(anomalies: list[DetectedAnomaly], row_count: int, weight: float) -> tuple[float, str | None]:
    """Points retirés à la Cohérence : part des lignes avec un constat Excel de cohérence encore ouvert."""
    extra = _summary_extra(anomalies)
    if extra is None:
        return 0.0, None
    rows = len(extra.get("flagged_rows") or [])
    outside = int(extra.get("outside_findings") or 0)
    if rows + outside == 0:
        return 0.0, None
    share = min(1.0, (rows + outside) / max(row_count, 1))
    penalty = weight * share
    where = f"{rows} ligne(s) sur {row_count}" + (f" et {outside} constat(s) hors du tableau (ligne TOTAL)" if outside else "")
    return penalty, f"−{penalty:.1f} point(s) : {where} avec un contrôle Excel à vérifier ({_kinds_text(extra, 'coherence')})."


def validity_cells(anomalies: list[DetectedAnomaly]) -> tuple[int, int, str | None]:
    """(cellules en défaut, cellules contrôlées, détail) des contrôles Excel de validité (types, formats, erreurs)."""
    extra = _summary_extra(anomalies)
    if extra is None or "checked_cells" not in extra:
        return 0, 0, None
    invalid = int(extra.get("validity_cells") or 0)
    # Une erreur Excel hors d'une colonne contrôlée compte aussi comme cellule contrôlée.
    return invalid, max(int(extra.get("checked_cells") or 0), invalid), _kinds_text(extra, "validity") or None


def uniqueness_rows(anomalies: list[DetectedAnomaly]) -> tuple[int, str | None]:
    """Lignes répétées repérées par les contrôles Excel (hors doublons exacts, déjà comptés)."""
    extra = _summary_extra(anomalies)
    if extra is None:
        return 0, None
    rows = len(extra.get("uniqueness_rows") or [])
    return rows, (_kinds_text(extra, "uniqueness") or None) if rows else None


def plausibility_rows(anomalies: list[DetectedAnomaly]) -> tuple[int, str | None]:
    extra = _summary_extra(anomalies)
    if extra is None:
        return 0, None
    rows = len(extra.get("plausibility_rows") or [])
    return rows, (_kinds_text(extra, "plausibility") or None) if rows else None


def learned(anomalies: list[DetectedAnomaly]) -> dict[str, Any] | None:
    """Ce que les contrôles Excel ont pu apprendre ou contrôler (pour dire si une dimension est mesurée)."""
    extra = _summary_extra(anomalies)
    if extra is None:
        return None
    out = dict(extra.get("learned") or {})
    out["summary_sheet"] = bool(extra.get("summary_sheet"))
    out["by_kind"] = dict(extra.get("by_kind") or {})
    return out
