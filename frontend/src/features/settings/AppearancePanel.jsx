import { useEffect, useState } from "react";

import { DuckMark } from "../../components/DuckMark";
import { useTheme } from "../../contexts/ThemeContext";
import { useTransientMessage } from "../../hooks/useTransientMessage";
import { getHealth } from "../../services/healthService";
import { THEMES, serverAccepts, windowLabel } from "../../theme/themes";

// What the server said its version was, kept between visits to the page so
// the newer swatches do not arrive a moment after the rest every time.
let knownApiVersion = null;

/**
 * Settings → Appearance: the theme the account wears on every device.
 *
 * Twenty-four swatches — ten year-round colours and fourteen that follow
 * the calendar — a switch to let the seasons take over, and one for the
 * southern hemisphere. A seasonal theme picked here is worn all year; with
 * the seasons followed, the pick is what the app wears between them.
 *
 * The eleven added after the first thirteen can only be saved by a server
 * that knows them, so an older server is offered the first thirteen and a
 * line saying there are more.
 */
export function AppearancePanel() {
  const theming = useTheme();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useTransientMessage();
  const [apiVersion, setApiVersion] = useState(knownApiVersion);

  useEffect(() => {
    let alive = true;
    getHealth()
      .then((health) => {
        knownApiVersion = health.apiVersion;
        if (alive) setApiVersion(health.apiVersion);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  if (!theming) return null;
  const { theme, prefs, calendarTheme, setPreferences, decor } = theming;

  async function save(partial) {
    setError("");
    setSaving(true);
    try {
      await setPreferences(partial);
    } catch (saveError) {
      setError(saveError.message || "Could not save the theme.");
    } finally {
      setSaving(false);
    }
  }

  // What this server can save, plus the pick itself whatever it is.
  const offered = THEMES.filter((item) => serverAccepts(item, apiVersion) || prefs.theme === item.id);
  const held = apiVersion === null ? 0 : THEMES.length - offered.length;
  const yearRound = offered.filter((item) => item.kind === "year");
  const seasonal = offered.filter((item) => item.kind !== "year");

  const swatch = (item) => {
    const picked = prefs.theme === item.id;
    const when = windowLabel(item);
    return (
      <button
        key={item.id}
        type="button"
        className={`theme-swatch ${picked ? "theme-swatch--on" : ""}`}
        onClick={() => save({ theme: item.id })}
        disabled={saving}
        aria-pressed={picked}
        aria-label={`${item.name}${when ? `, ${when}` : ""}`}
        title={item.blurb}
      >
        <span className="theme-swatch__dot" style={{ background: item.accent, boxShadow: `0 0 0 3px ${item.ground}` }}>
          {item.dress && (
            <span className="theme-swatch__duck">
              <DuckMark dress={item.dress} title="" />
            </span>
          )}
        </span>
        <span className="theme-swatch__name">{item.name}</span>
        {when && <span className="theme-swatch__when">{when}</span>}
        {item.id === "adjacent" && <span className="theme-swatch__when">default</span>}
      </button>
    );
  };

  return (
    <section className="settings-section">
      <div className="settings-section__header">
        <h2>Appearance</h2>
        <p>The colour the app wears, on every device you sign in on.</p>
      </div>

      <div className="settings-card">
        <div className="settings-card__title">Theme</div>
        <div className="settings-card__text">
          Adjacent is the one it ships with. A seasonal theme can be worn all year, or let the
          calendar choose below. The duck stays yellow whatever you pick.
        </div>

        <div aria-live="polite">{error && <div className="settings-error">{error}</div>}</div>

        <div className="theme-group" role="group" aria-label="Year-round themes">
          <span className="theme-group__label">Year-round</span>
          <div className="theme-swatches">{yearRound.map(swatch)}</div>
        </div>
        <div className="theme-group" role="group" aria-label="Seasonal themes">
          <span className="theme-group__label">With the calendar</span>
          <div className="theme-swatches">{seasonal.map(swatch)}</div>
        </div>
        {held > 0 && (
          <div className="settings-card__text">
            {held} more {held === 1 ? "look needs" : "looks need"} a newer server. Update the server and they appear here.
          </div>
        )}

        <div className="theme-row">
          <button
            type="button"
            role="switch"
            aria-checked={prefs.seasonal}
            className={`switch ${prefs.seasonal ? "switch--on" : ""}`}
            onClick={() => save({ seasonal: !prefs.seasonal })}
            disabled={saving}
            aria-label="Follow the seasons"
          >
            <span className="switch__knob" />
          </button>
          <div>
            <div className="theme-row__title">Follow the seasons</div>
            <div className="theme-row__text">
              Spring, summer, autumn and winter, with the holidays on their days. Between them the
              app wears the theme picked above. Right now the calendar would wear{" "}
              <strong>{calendarTheme.name}</strong>.
            </div>
          </div>
        </div>

        {prefs.seasonal && (
          <div className="theme-row">
            <button
              type="button"
              role="switch"
              aria-checked={prefs.southern}
              className={`switch ${prefs.southern ? "switch--on" : ""}`}
              onClick={() => save({ southern: !prefs.southern })}
              disabled={saving}
              aria-label="Seasons as in the southern hemisphere"
            >
              <span className="switch__knob" />
            </button>
            <div>
              <div className="theme-row__title">Seasons as in the southern hemisphere</div>
              <div className="theme-row__text">Summer in December, winter in June. The holidays keep their dates.</div>
            </div>
          </div>
        )}

        {decor && (
          <div className="theme-row">
            <button
              type="button"
              role="switch"
              aria-checked={decor.enabled}
              className={`switch ${decor.enabled ? "switch--on" : ""}`}
              onClick={() => decor.setEnabled(!decor.enabled)}
              aria-label="Seasonal decorations"
            >
              <span className="switch__knob" />
            </button>
            <div>
              <div className="theme-row__title">Seasonal decorations</div>
              <div className="theme-row__text">
                Small touches on Home and the player bar while a calendar theme is worn: snow,
                leaves, lanterns and the like. The colours and the duck&apos;s dress stay either
                way. This is for this browser only.
              </div>
            </div>
          </div>
        )}

        <div className="theme-wearing">
          Wearing <strong>{theme.name}</strong>
          {prefs.seasonal && theme.id !== prefs.theme ? ` for the season, over ${themeNameOf(prefs.theme)}` : ""}.
        </div>
      </div>
    </section>
  );
}

function themeNameOf(id) {
  return THEMES.find((item) => item.id === id)?.name || "Adjacent";
}
