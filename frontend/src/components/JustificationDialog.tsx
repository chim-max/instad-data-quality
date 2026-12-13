"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Spinner, btnDanger, btnPrimary, btnSecondary, fieldLabel, inputClass } from "@/components/ui";

const MAX_CHARS = 1000;

/**
 * Fenêtre modale de justification (Rejeter) ou de commentaire (Valider une valeur modifiée).
 * Focus piégé dans la fenêtre, Échap ferme, le focus revient ensuite à l'élément d'origine.
 */
export function JustificationDialog({
  title,
  description,
  mode,
  initialText = "",
  busy = false,
  error,
  onConfirm,
  onCancel,
}: {
  title: string;
  description?: string;
  /** reject : justification obligatoire. validate : commentaire facultatif. */
  mode: "reject" | "validate";
  initialText?: string;
  busy?: boolean;
  error?: string | null;
  onConfirm: (text: string) => void;
  onCancel: () => void;
}) {
  const [text, setText] = useState(initialText.slice(0, MAX_CHARS));
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const titleId = useId();
  const descId = useId();
  const fieldId = useId();
  const required = mode === "reject";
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
      ...dialogRef.current.querySelectorAll<HTMLElement>("textarea, button:not([disabled]), input, select, a[href]"),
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
            className={required ? btnDanger : btnPrimary}
            disabled={!canConfirm}
            onClick={() => onConfirm(text.trim())}
          >
            {required ? "Confirmer le rejet" : "Confirmer la validation"}
          </button>
        </div>
      </div>
    </div>
  );
}
