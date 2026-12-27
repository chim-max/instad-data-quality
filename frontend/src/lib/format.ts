// Affichage des valeurs de fichiers Excel (affichage seulement : la valeur stockée ne change pas).

const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})(?:([T ])(\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?)?$/;

/**
 * Date ISO → jj/mm/aaaa (avec hh:mm si l'heure n'est pas minuit) ; tout autre texte est rendu tel quel.
 * `realDatesOnly` : ne convertit que les dates complètes « 2026-01-05T00:00:00 », forme envoyée par
 * le serveur pour une vraie date Excel ; un texte « 2026-01-05 » saisi dans une cellule reste intact.
 */
export function formatExcelDate(text: string, realDatesOnly = false): string {
  const m = ISO_DATE.exec(text);
  if (!m) return text;
  const [, y, mo, d, sep, h, mi] = m;
  if (realDatesOnly && sep !== "T") return text;
  const time = h && (h !== "00" || mi !== "00") ? ` ${h}:${mi}` : "";
  return `${d}/${mo}/${y}${time}`;
}
