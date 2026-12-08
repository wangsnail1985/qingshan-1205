/**
 * Shared mascot assets (served from ``dashboard/public``).
 * Prefer ``OctopEmptyMascot`` / ``EmptyState variant="mascot"`` over hardcoding.
 *
 * Static PNGs come in light/dark pairs - pick by theme so the mascot blends
 * with the background in both modes.
 */
export const MASCOT_EMPTY_LIGHT = "/coxwork-mascot-empty-light.png";
export const MASCOT_EMPTY_DARK = "/coxwork-mascot-empty-dark.png";
export const MASCOT_PEEK_LIGHT = "/coxwork-mascot-peek-light.png";
export const MASCOT_PEEK_DARK = "/coxwork-mascot-peek-dark.png";

/** Kept for callers that cannot read the theme (legacy single-asset id). */
export const OCTOP_EMPTY_MASCOT_SRC = MASCOT_EMPTY_LIGHT;

export function mascotEmptySrc(isDark: boolean): string {
  return isDark ? MASCOT_EMPTY_DARK : MASCOT_EMPTY_LIGHT;
}

export function mascotPeekSrc(isDark: boolean): string {
  return isDark ? MASCOT_PEEK_DARK : MASCOT_PEEK_LIGHT;
}
