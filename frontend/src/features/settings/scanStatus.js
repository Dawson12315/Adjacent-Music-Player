import { ago } from "./watchStatus";

/**
 * What the two scan cards in Settings say while a scan runs.
 *
 * The scan button used to count the tracks added, and that count stays at 0
 * right through a scan that finds nothing new. The first scan after an update
 * reads every file again and adds none, so the button said "Scanning… 0
 * added" for most of an hour and read as a scan that would not start. Files
 * read always moves, so the button counts those.
 *
 * The line under it says how the scan began, because the folder watcher and
 * the daily scan start one without anybody pressing anything; the card that
 * has to wait says what it is waiting for, so a greyed-out button is never
 * the whole answer.
 *
 * Returns null when nothing is running, else
 * { scan: { label, line }, reread: { label, line } }, where `line` is a
 * { tone, text } like the other status lines in Settings, or null.
 */
export function describeScan(progress, { now = Date.now() } = {}) {
  if (!progress?.is_running) return null;

  const read = whole(progress.files_seen);
  const added = whole(progress.added);
  const addedTail = added > 0 ? `, ${added.toLocaleString()} added` : "";
  const line = startedLine(progress, now);

  if (progress.reread) {
    return {
      scan: {
        label: "Scan library now",
        line: { tone: "muted", text: "Every file is being read again. A scan can start when that is done." },
      },
      reread: {
        label: `Reading… ${files(read)}${addedTail}`,
        line,
      },
    };
  }

  return {
    scan: {
      // Before the first hundred files are reported there is nothing to count.
      label: read > 0 ? `Scanning… ${files(read)} read${addedTail}` : "Scanning…",
      line,
    },
    reread: {
      label: "Read every file again",
      line: { tone: "muted", text: "A scan is running. This can start when it is done." },
    },
  };
}

function startedLine(progress, now) {
  const text = startedText(progress, now);
  return text ? { tone: "ok", text } : null;
}

/** `source` is who asked the server for the scan (services/scan_runner.py). */
function startedText(progress, now) {
  const when = progress.started_at ? ` ${ago(progress.started_at, now)}` : "";

  switch (progress.source) {
    case "watch-catch-up":
      return `Started by itself${when}, when the server came up, to catch up with the music folder.`;
    case "watch":
      return `Started by itself${when}: the music folder changed.`;
    case "scheduled":
      return when ? `The daily scan, started${when}.` : "The daily scan.";
    default:
      return when ? `Started${when}.` : null;
  }
}

function files(count) {
  return `${count.toLocaleString()} file${count === 1 ? "" : "s"}`;
}

function whole(value) {
  const number = Math.floor(Number(value));
  return Number.isFinite(number) && number > 0 ? number : 0;
}
