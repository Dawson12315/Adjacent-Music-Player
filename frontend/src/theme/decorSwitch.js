import { useCallback, useMemo, useState } from "react";

/** Whether this browser shows the seasonal decorations. On unless switched off. */
export const DECOR_STORAGE_KEY = "adjacent.decor.enabled";

function read() {
  try {
    return localStorage.getItem(DECOR_STORAGE_KEY) !== "0";
  } catch {
    return true;
  }
}

/**
 * The switch behind Settings → Appearance → "Seasonal decorations". Kept in
 * this browser, not on the account: it is about what this screen shows. The
 * colours and the duck's dress are the theme and stay either way.
 */
export function useSeasonalDecor() {
  const [enabled, setEnabledState] = useState(read);

  const setEnabled = useCallback((next) => {
    setEnabledState(Boolean(next));
    try {
      localStorage.setItem(DECOR_STORAGE_KEY, next ? "1" : "0");
    } catch {
      /* storage can be absent; the choice still holds for the session */
    }
  }, []);

  return useMemo(() => ({ enabled, setEnabled }), [enabled, setEnabled]);
}
