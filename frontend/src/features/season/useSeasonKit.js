import { useTheme } from "../../contexts/ThemeContext";
import { decorFor } from "../../theme/seasonDecor";

/**
 * The worn theme's decoration kit, or null: a year-round colour has none,
 * and Settings → Appearance can switch the decorations off in this browser.
 */
export function useSeasonKit() {
  const theming = useTheme();
  if (!theming?.decor?.enabled) return null;
  return decorFor(theming.theme?.id);
}
