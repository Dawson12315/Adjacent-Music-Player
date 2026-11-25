import { useState } from "react";

import { usePolling } from "../../hooks/usePolling";
import { getMusicDataStatus, runMusicDataNow, stopMusicData } from "../../services/musicDataService";
import { resumeMusicbrainzBackfill } from "../../services/settingsService";
import { describeMusicData, describeMusicDataCoverage } from "./musicDataStatus";

const STATUS_POLL_MS = 10000;

/**
 * Settings → Automation → Music data.
 *
 * The switch for the nightly fetch of genres, similar artists and similar
 * tracks from MusicBrainz and ListenBrainz, which radio and recommendations
 * stand on. On by default. No key, no account, and nothing about the people
 * using the server is sent (see docs/music-data.md).
 */
export function MusicDataCard({ settings, updateField, toggleField }) {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  async function refresh() {
    try {
      setStatus(await getMusicDataStatus());
      setError(null);
    } catch (problem) {
      setError(problem?.message || "Could not read the music data status.");
    }
  }

  usePolling(refresh, STATUS_POLL_MS, true);

  async function act(action, failure) {
    setBusy(true);
    try {
      await action();
      await refresh();
    } catch (problem) {
      setError(problem?.message || failure);
    } finally {
      setBusy(false);
    }
  }

  const running = Boolean(status?.job?.is_running);
  const line = describeMusicData(status, settings.music_data_enabled);
  const coverage = describeMusicDataCoverage(status);
  const canStart = Boolean(settings.music_data_enabled && status?.job?.enabled && !running);
  const waiting = status?.tracks_waiting_for_id || 0;
  const matching = Boolean(status?.matching_running);

  return (
    <div className="settings-card">
      <div className="settings-card__title">Music data</div>
      <div className="settings-card__text">
        Fetch genres, similar artists and similar tracks for your library from MusicBrainz and ListenBrainz, the open
        music catalogues. This is what radio and recommendations stand on. It needs no key and no account. Only the
        catalogue ids of your tracks are sent, and nothing about who listens. Genres you set by hand are never
        changed.
      </div>

      <label className="field field--inline">
        <input type="checkbox" checked={settings.music_data_enabled} onChange={() => toggleField("music_data_enabled")} />
        <span>Fetch music data nightly</span>
      </label>

      <label className="field">
        <span className="field__label">Nightly run time</span>
        <input
          className="input"
          type="time"
          value={settings.music_data_time}
          onChange={(event) => updateField("music_data_time", event.target.value)}
        />
        <span className="field__hint">At most 75 minutes a night, about one request a second.</span>
      </label>

      {line ? (
        <div className={`watch-status watch-status--${line.tone}`} role="status">
          <span className="watch-status__dot" aria-hidden="true" />
          <span>{line.text}</span>
        </div>
      ) : null}
      {coverage ? <div className="field__hint">{coverage}</div> : null}
      {waiting || matching ? (
        <div className="field__hint">
          {matching
            ? `Matching tracks to MusicBrainz now${waiting ? `, ${waiting.toLocaleString()} to go` : ""}.`
            : `${waiting.toLocaleString()} ${waiting === 1 ? "track has" : "tracks have"} not been matched to MusicBrainz yet, so nothing can be fetched for ${waiting === 1 ? "it" : "them"}.`}
        </div>
      ) : null}
      {error ? <div className="field__hint">{error}</div> : null}
      <div className="field__hint">
        Genre data © MusicBrainz contributors (CC BY-NC-SA). Similarity data from ListenBrainz (public domain).
      </div>

      <div className="settings-card__actions">
        {running ? (
          <button type="button" className="btn btn--sm" onClick={() => act(stopMusicData, "Could not stop the run.")} disabled={busy}>
            {busy ? "Stopping…" : "Stop"}
          </button>
        ) : (
          <button type="button" className="btn btn--sm" onClick={() => act(runMusicDataNow, "Could not start the run.")} disabled={!canStart || busy}>
            {busy ? "Starting…" : "Fetch now"}
          </button>
        )}
        {waiting && !matching ? (
          <button type="button" className="btn btn--sm" onClick={() => act(resumeMusicbrainzBackfill, "Could not start the matching.")} disabled={busy}>
            Match tracks now
          </button>
        ) : null}
      </div>
    </div>
  );
}
