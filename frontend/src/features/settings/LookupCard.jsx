import { useEffect, useState } from "react";

import { usePolling } from "../../hooks/usePolling";
import { getLookups, runLookupsNow, stopLookups, undoAllLookups, undoLookups } from "../../services/lookupService";
import { describeChange, describeLookups, shortPath, sourceLink } from "./lookupStatus";

const STATUS_POLL_MS = 10000;
const PAGE = 50;

/**
 * Settings → Automation → Fill in what files do not say.
 *
 * The switch for asking MusicBrainz what an untagged album's tracks are
 * called, the list of every field that was filled in that way, and the way
 * to put any of them back. Off by default: asking sends the album and artist
 * names read off folders and file names (or only the lengths of an album's
 * tracks), which is the admin's decision. See docs/library-scan.md.
 */
export function LookupCard({ settings, toggleField, onLibraryChanged, savedCount = 0 }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [shown, setShown] = useState(PAGE);
  const [confirmAll, setConfirmAll] = useState(false);

  async function refresh(limit = shown) {
    try {
      setData(await getLookups({ limit: open ? limit : 1 }));
      setError(null);
    } catch (problem) {
      // A server from before lookups has no such page: the card says so once
      // and offers nothing.
      setError(problem?.status === 404 ? "This server is too old for lookups. Update it to use them." : problem?.message || "Could not read the lookups.");
    }
  }

  usePolling(refresh, STATUS_POLL_MS, true);

  // The switch takes effect when the settings are saved: read the server's
  // side of it straight away, so "Look up now" is there without a wait.
  useEffect(() => {
    if (savedCount) refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedCount]);

  async function act(action, failure, changesLibrary = false) {
    setBusy(true);
    try {
      await action();
      await refresh();
      if (changesLibrary) onLibraryChanged?.();
    } catch (problem) {
      setError(problem?.message || failure);
    } finally {
      setBusy(false);
      setConfirmAll(false);
    }
  }

  async function show(limit) {
    setOpen(true);
    setShown(limit);
    try {
      setData(await getLookups({ limit }));
    } catch (problem) {
      setError(problem?.message || "Could not read the lookups.");
    }
  }

  const running = Boolean(data?.status?.running);
  const line = describeLookups(data, settings.lookup_enabled);
  const total = data?.total || 0;
  const changes = open ? data?.changes || [] : [];
  const canStart = Boolean(settings.lookup_enabled && data?.enabled && !running);

  return (
    <div className="settings-card">
      <div className="settings-card__title">Fill in what files do not say</div>
      <div className="settings-card__text">
        For files with no usable tags, ask MusicBrainz, the open music catalogue, what an album&apos;s tracks are
        called. It only fills in what a file left empty, or a title that is only &ldquo;Track 05&rdquo;. It never
        changes anything a tag gave or anything you set by hand, and it leaves a file alone unless the album&apos;s
        track count and track lengths match. To ask, it sends the album and artist names read off your folders and
        file names, or only the lengths of an album&apos;s tracks. No file is sent, and nothing about who listens.
      </div>

      <label className="field field--inline">
        <input type="checkbox" checked={Boolean(settings.lookup_enabled)} onChange={() => toggleField("lookup_enabled")} />
        <span>Fill gaps from MusicBrainz after each scan</span>
      </label>

      {line ? (
        <div className={`watch-status watch-status--${line.tone}`} role="status">
          <span className="watch-status__dot" aria-hidden="true" />
          <span>{line.text}</span>
        </div>
      ) : null}
      {error ? <div className="field__hint">{error}</div> : null}
      <div className="field__hint">
        About one request a second, so a big library takes several scans to get through. Everything filled in is
        listed here and can be put back; a field you put back is never filled again.
      </div>

      <div className="settings-card__actions">
        {running ? (
          <button type="button" className="btn btn--sm" onClick={() => act(stopLookups, "Could not stop the lookups.")} disabled={busy}>
            {busy ? "Stopping…" : "Stop"}
          </button>
        ) : (
          <button type="button" className="btn btn--sm" onClick={() => act(runLookupsNow, "Could not start the lookups.")} disabled={!canStart || busy}>
            {busy ? "Starting…" : "Look up now"}
          </button>
        )}
        {total ? (
          <button type="button" className="btn btn--sm" onClick={() => (open ? setOpen(false) : show(PAGE))}>
            {open ? "Hide what was filled in" : `Show what was filled in (${total.toLocaleString()})`}
          </button>
        ) : null}
      </div>

      {open && changes.length ? (
        <>
          <ul className="lookup-list">
            {changes.map((entry) => (
              <li key={entry.track_id} className="lookup-list__item">
                <div className="lookup-list__file" title={entry.file}>{shortPath(entry.file)}</div>
                <ul className="lookup-list__changes">
                  {entry.changes.map((change) => {
                    const link = sourceLink(change);
                    return (
                      <li key={change.field}>
                        {describeChange(change)}
                        {link ? (
                          <>
                            {" · "}
                            <a className="lookup-list__source" href={link} target="_blank" rel="noreferrer noopener">
                              MusicBrainz
                            </a>
                          </>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
                <button
                  type="button"
                  className="btn btn--sm"
                  onClick={() => act(() => undoLookups([entry.track_id]), "Could not put that back.", true)}
                  disabled={busy}
                >
                  Put back
                </button>
              </li>
            ))}
          </ul>

          <div className="settings-card__actions">
            {total > changes.length ? (
              <button type="button" className="btn btn--sm" onClick={() => show(shown + PAGE)} disabled={busy || shown >= 500}>
                {shown >= 500 ? "Showing the first 500" : "Show more"}
              </button>
            ) : null}
            {confirmAll ? (
              <>
                <button type="button" className="btn btn--sm" onClick={() => setConfirmAll(false)} disabled={busy}>
                  Cancel
                </button>
                <button type="button" className="btn btn--sm btn--danger" onClick={() => act(undoAllLookups, "Could not put them back.", true)} disabled={busy}>
                  {busy ? "Putting back…" : `Put back all ${total.toLocaleString()}`}
                </button>
              </>
            ) : (
              <button type="button" className="btn btn--sm" onClick={() => setConfirmAll(true)} disabled={busy}>
                Put everything back
              </button>
            )}
          </div>
        </>
      ) : null}
    </div>
  );
}
