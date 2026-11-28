import { createContext, useContext } from "react";

/**
 * The theme the app wears: `{ theme, dress, prefs, setPreferences,
 * calendarTheme, decor }`. Null outside the provider — the duck then wears
 * nothing, which is the default anyway. `decor` is this browser's switch
 * for the seasonal decorations: `{ enabled, setEnabled }`.
 */
export const ThemeContext = createContext(null);

export function useTheme() {
  return useContext(ThemeContext);
}
