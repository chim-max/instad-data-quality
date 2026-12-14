"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Spinner, btnDanger, btnPrimary, btnSecondary, fieldLabel, inputClass } from "@/components/ui";

const MAX_CHARS = 1000;

/** Case à cocher « appliquer aussi à cet autre détecteur de la même cellule ». */
export type ChecklistItem = { id: string; label: string; checked: boolean };

/**
 * Fenêtre modale de justification : Rejeter (obligatoire), Confirmer une valeur qui viole une
 * règle certaine (obligatoire, avec avertissement) ou Valider une valeur modifiée (facultatif).
 * Focus piégé dans la fenêtre, Échap ferme, le focus revient ensuite à l'élément d'origine.
 */
export function JustificationDialog({
  title,
  description,
  mode,
  initialText = "",
  busy = false,
  error,
  warning,
  checklist,
  checklistTitle,
  onConfirm,
  onCancel,
}: {
  title: string;
  description?: string;
  /** reject / confirm : justification obligatoire. validate : commentaire facultatif. */
  mode: "reject" | "validate" | "confirm";
  initialText?: string;
  busy?: boolean;
  error?: string | null;
  /** Avertissement affiché en évidence (ex. la cellule viole une règle certaine). */
  warning?: string;
  /** Autres détecteurs de la même cellule auxquels appliquer aussi la décision. */
  checklist?: ChecklistItem[];
  checklistTitle?: string;
  onConfirm: (text: string, checkedIds: string[]) => void;
  onCancel: () => void;
}) {
  const [text, setText] = useState(initialText.slice(0, MAX_CHARS));
  const [checked, setChecked] = useState<Set<string>>(
    () => new Set((checklist ?? []).filter((c) => c.checked).map((c) => c.id)),
  );
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const titleId = useId();
  const descId = useId();
  const fieldId = useId();
  const required = mode !== "validate";
  const canConfirm = !busy && (!required || text.trim().length > 0);

  // Focus initial + restauration du focus à la fermeture.
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    textareaRef.current?.focus();
    return () => previous?.focus?.();
  }, []);

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === "Escape") {
      event.preventDefault();
      if (!busy) onCancel();
      return;
    }
    if (event.key !== "Tab" || !dialogRef.current) return;
    // Piège à focus : Tab / Maj+Tab bouclent sur les éléments de la fenêtre.
    const focusable = [
      ...dialogRef.current.querySelectorAll<HTMLElement>(
        "textarea, button:not([disabled]), input:not([disabled]), select, a[href]",
      ),
    ];
    if (focusable.length === 0) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#0b1220]/50 p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descId : undefined}
        onKeyDown={onKeyDown}
        className="flex w-full max-w-2xl flex-col gap-4 rounded-card border border-outline-variant bg-surface-lowest p-6 shadow-xl"
      >
        <h2 id={titleId} className="text-title text-primary">
          {title}
        </h2>
        {description ? (
          <p id={descId} className="text-body-sm text-on-surface-variant">
            {description}
          </p>
        ) : null}
        {warning ? (
          <p role="note" className="flex items-start gap-2 rounded-tile border border-warning/40 bg-warning-container px-3 py-2 text-body-sm text-on-warning-container">
            <span aria-hidden="true">⚠</span>
            <span>{warning}</span>
          </p>
        ) : null}
        {checklist && checklist.length > 0 ? (
          <fieldset className="flex flex-col gap-2 rounded-tile border border-outline-variant bg-surface-low p-3">
            <legend className="px-1 text-body-sm text-on-surface">
              {checklistTitle ?? "Appliquer aussi à celles-ci ?"}
            </legend>
            {checklist.map((item) => (
              <label key={item.id} className="flex items-center gap-2 text-body-sm text-on-surface">
                <input
                  type="checkbox"
                  className="h-4 w-4 accent-[#0b2e6b]"
                  checked={checked.has(item.id)}
                  onChange={() =>
                    setChecked((prev) => {
                      const next = new Set(prev);
                      if (next.has(item.id)) next.delete(item.id);
                      else next.add(item.id);
                      return next;
                    })
                  }
                />
                {item.label}
              </label>
            ))}
          </fieldset>
        ) : null}
        <div>
          <label htmlFor={fieldId} className={fieldLabel}>
            {required ? "Justification (obligatoire)" : "Commentaire (facultatif)"}
          </label>
          <textarea
            id={fieldId}
            ref={textareaRef}
            rows={6}
            value={text}
            maxLength={MAX_CHARS}
            required={required}
            aria-required={required}
            onChange={(e) => setText(e.target.value)}
            placeholder={
              required
                ? "Ex. : « Valeur vérifiée sur le questionnaire papier : ce n’est pas une erreur. »"
                : "Ex. : « Valeur corrigée d’après la fiche de collecte. »"
            }
            className={`${inputClass} min-h-32 resize-y`}
          />
          <p className="mt-1 text-right text-body-sm tabular-nums text-on-surface-variant" aria-live="polite">
            {text.length} / {MAX_CHARS} caractères
          </p>
        </div>
        {error ? (
          <p role="alert" className="text-body-sm text-danger">
            {error}
          </p>
        ) : null}
        <div className="flex flex-wrap items-center justify-end gap-2">
          {busy ? <Spinner /> : null}
          <button type="button" className={btnSecondary} onClick={onCancel} disabled={busy}>
            Annuler
          </button>
          <button
            type="button"
            className={mode === "reject" ? btnDanger : btnPrimary}
            disabled={!canConfirm}
            onClick={() => onConfirm(text.trim(), [...checked])}
          >
            {mode === "reject" ? "Confirmer le rejet" : mode === "confirm" ? "Confirmer la valeur" : "Confirmer la validation"}
          </button>
        </div>
      </div>
    </div>
  );
}
