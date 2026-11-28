import { useCallback, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";

import { ErrorBoundary } from "./ErrorBoundary";

import { Icon } from "./Icon";
import { PageHeader } from "./PageHeader";
import { SearchBar } from "./SearchBar";
import { Sidebar } from "./Sidebar";
import { EditTrackModal } from "../features/metadata/EditTrackModal";
import { PlayerBar } from "../features/player/PlayerBar";
import { QueuePanel } from "../features/player/QueuePanel";
import { SeasonSky } from "../features/season/SeasonDecor";
import { LyricsPanel } from "../features/player/LyricsPanel";
import { useLibrary } from "../contexts/LibraryContext";
import { useNotifications } from "../contexts/NotificationContext";
import { usePlayer } from "../contexts/PlayerContext";
import { useNavigation } from "../hooks/useNavigation";
import { Toast } from "./Toast";

/** Views that browse a list and want the shared search field above them. */
const SEARCHABLE_VIEWS = new Set(["tracks", "artists", "albums", "genres", "playlist"]);

export function AppLayout() {
  const location = useLocation();
  const { editingTrack } = useLibrary();
  const { isQueueOpen, isLyricsOpen } = usePlayer();
  const { notice, clearNotice } = useNotifications();
  const { activeView, searchQuery, setSearchQuery } = useNavigation();

  // Every sidebar link calls onNavigate, which is how the drawer closes behind you on
  // mobile — driven by the interaction rather than by watching the location.
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);
  const closeDrawer = useCallback(() => setIsDrawerOpen(false), []);

  return (
    <div className={`app-layout ${isDrawerOpen ? "app-layout--drawer-open" : ""}`}>
      <button
        className="drawer-toggle"
        type="button"
        aria-label="Open navigation"
        aria-expanded={isDrawerOpen}
        onClick={() => setIsDrawerOpen((open) => !open)}
      >
        <Icon name="menu" size={20} />
      </button>

      {isDrawerOpen && (
        <div
          className="sidebar__scrim"
          onClick={closeDrawer}
          role="presentation"
        />
      )}

      <Sidebar onNavigate={closeDrawer} />

      <main className="main-content">
        <div className={`content-layout ${isQueueOpen || isLyricsOpen ? "content-layout--queue-open" : ""}`}>
          <div className="content-layout__main">
            {/* The season hangs beside Home's greeting, and scrolls away with it. */}
            {activeView === "home" && (
              <div className="season-anchor">
                <SeasonSky />
              </div>
            )}

            <PageHeader />

            {SEARCHABLE_VIEWS.has(activeView) && (
              <div className="search-bar">
                <SearchBar
                  value={searchQuery}
                  onChange={setSearchQuery}
                  label={activeView}
                />
              </div>
            )}

            <section className="main-content__body">
              <ErrorBoundary resetKey={location.pathname}>
                <Outlet />
              </ErrorBoundary>
            </section>
          </div>

          {isQueueOpen && <QueuePanel />}
          {isLyricsOpen && <LyricsPanel />}
        </div>
      </main>

      <PlayerBar />

      <Toast notice={notice} onDismiss={clearNotice} />

      {editingTrack && <EditTrackModal key={editingTrack.id} />}
    </div>
  );
}
