import { useEffect, useState } from "react";

import { getKeptNames, putBackAllKeptNames, putBackKeptNames } from "../../services/keptNamesService";
import { describeKept, describeKeptName } from "./keptNames";

/**
 * Settings → Automation → Names kept from an older version.
 *
 * Older versions of Adjacent showed certain artists and albums under another
 * name than their files give, from a list built into the server. This
 * version shows a name as the file gives it. The names that list had already
 * changed in this library are kept as they are, and listed here so any of
 * them can be put back. The card shows nothing on a library that has none,
 * which is every library set up on this version. See docs/library-scan.md.
 */
export function KeptNamesCard({ onLibraryChanged }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [confirmAll, setConfirmAll] = useState(false);

  async function refresh() {
    try {
      setData(await getKeptNames());
      setError(null);
    } catch (problem) {
      // A server from before this has no such page, and nothing to list.
      if (problem?.status !== 404) setError(problem?.message || "Could not read the kept names.");
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function act(action, failure) {
    setBusy(true);
    try {
      await action();
      await refresh();
      onLibraryChanged?.();
    } catch (problem) {
      setError(problem?.message || failure);
    } finally {
      setBusy(false);
      setConfirmAll(false);
    }
  }

  const summary = describeKept(data);
  if (!summary) return error ? <div className="field__hint">{error}</div> : null;
  const names = data.names || [];

  return (
    <div className="settings-card">
      <div className="settings-card__title">Names kept from an older version</div>
      <div className="settings-card__text">
        Older versions of Adjacent showed some artists and albums under another name than their files give. This
        version shows every name as the file gives it. The names that were already changed in this library are kept
        as they are, and new files of the same artist join them. Put a name back to show it as the files have it.
      </div>
      {error ? <div className="field__hint">{error}</div> : null}

      <div className="settings-card__actions">
        <button type="button" className="btn btn--sm" onClick={() => setOpen(!open)}>
          {open ? "Hide the kept names" : `Show the kept names (${summary})`}
        </button>
      </div>

      {open ? (
        <>
          <ul className="lookup-list">
            {names.map((name) => (
              <li key={`${name.field}:${name.shown}:${name.in_files}`} className="lookup-list__item">
                <div className="lookup-list__changes">{describeKeptName(name)}</div>
                <button
                  type="button"
                  className="btn btn--sm"
                  onClick={() => act(() => putBackKeptNames([name]), "Could not put that name back.")}
                  disabled={busy}
                >
                  Put back
                </button>
              </li>
            ))}
          </ul>

          <div className="settings-card__actions">
            {confirmAll ? (
              <>
                <button type="button" className="btn btn--sm" onClick={() => setConfirmAll(false)} disabled={busy}>
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn btn--sm btn--danger"
                  onClick={() => act(putBackAllKeptNames, "Could not put the names back.")}
                  disabled={busy}
                >
                  {busy ? "Putting back…" : `Put back all ${data.total.toLocaleString()}`}
                </button>
              </>
            ) : (
              <button type="button" className="btn btn--sm" onClick={() => setConfirmAll(true)} disabled={busy}>
                Put every name back
              </button>
            )}
          </div>
        </>
      ) : null}
    </div>
  );
}
