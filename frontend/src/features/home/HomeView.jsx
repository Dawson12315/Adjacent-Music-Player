import { useCallback } from "react";
import { Link, useNavigate } from "react-router-dom";

import { getGreeting, useHomeData } from "./useHomeData";
import { dayLineFor } from "../../theme/themes";
import { useTheme } from "../../contexts/ThemeContext";
import { Artwork } from "../../components/Artwork";
import { DuckMark } from "../../components/DuckMark";
import { Icon } from "../../components/Icon";
import { CardGridSkeleton } from "../library/TrackListSkeleton";
import { useAuth } from "../../contexts/AuthContext";
import { useLibrary } from "../../contexts/LibraryContext";
import { usePlayer } from "../../contexts/PlayerContext";
import { buildGenrePath, buildPlaylistPath, buildStationPath } from "../../hooks/useNavigation";
import { resolveAlbumArtwork, resolvePlaylistArtwork, resolveStationArtwork } from "../../utils/artwork";
import { creditLine, recordArtist } from "../../utils/credits";
import { stationKindLabel } from "../player/radio";
import { SeasonCorner, SeasonGhost, SeasonGlyph } from "../season/SeasonDecor";
import { useSeasonKit } from "../season/useSeasonKit";

/**
 * The landing surface.
 *
 * There was no home page at all before — "/" was the raw track list, all 36,534 rows,
 * page one of 731. The listening data shows what that cost: 95% of plays started from
 * "library" browsing and only 4.6% from a playlist, because nothing surfaced anything.
 */
export function HomeView() {
  const { currentUser } = useAuth();
  const { playlists, albumArtworkMap, artists, albums, trackCount } = useLibrary();
  const { playTrack, playStation, deleteStationById } = usePlayer();
  // "Happy Halloween." on the day itself, never for a whole season.
  // The newer days greet only an app that is wearing them.
  const worn = useTheme()?.theme?.id;
  const dayLine = dayLineFor(new Date(), worn);
  const navigate = useNavigate();
  const home = useHomeData();

  const playFrom = useCallback(
    (track, list, sourceType) => {
      playTrack(track, list, { source_type: sourceType, source_id: null });
    },
    [playTrack],
  );

  const artworkFor = useCallback(
    (track) => resolveAlbumArtwork(track.album, albumArtworkMap, recordArtist(track)),
    [albumArtworkMap],
  );

  return (
    <div className="home">
      <div className="home__greeting">
        <DuckMark tile className="home__greeting-mark" />
        <div className="home__greeting-text">
          <h1>{getGreeting()}</h1>
          <p>
            {currentUser?.username ? `Welcome back, ${currentUser.username}.` : "Welcome back."}{" "}
            {trackCount > 0 && `${trackCount.toLocaleString()} tracks waiting.`}
            {dayLine && <span className="home__day-line"> {dayLine}</span>}
          </p>
        </div>
      </div>

      {/* Quick access: the six most recent things, as wide tiles */}
      {home.recentlyPlayed.length > 0 && (
        <div className="home__quick">
          {home.recentlyPlayed.slice(0, 6).map((track) => (
            <button
              key={`quick-${track.id}`}
              className="quick-tile"
              type="button"
              onClick={() => playFrom(track, home.recentlyPlayed, "library")}
            >
              <Artwork
                artwork={artworkFor(track)}
                className="quick-tile__art"
                size={52}
              />
              <span className="quick-tile__body">
                <span className="quick-tile__name">{track.title}</span>
                <span className="quick-tile__meta">{creditLine(track)}</span>
              </span>
            </button>
          ))}
        </div>
      )}

      {home.stations?.length > 0 && playStation && (
        <section className="rail">
          <div className="section-head">
            <h2 className="section-head__title">
              <Icon name="radio" size={16} /> Recent stations
            </h2>
            <span className="section-head__subtitle">Pick up a station where you left it</span>
          </div>
          <div className="rail__scroller scroll-x">
            {home.stations.map((station) => (
              <div key={station.id} className="station-card__wrap">
                <button
                  className="entity-card station-card"
                  type="button"
                  // Opens the station; nothing plays until Play or a track
                  // is pressed on its page.
                  onClick={() => navigate(buildStationPath(station.id))}
                  aria-label={`Open ${station.name}`}
                >
                  <span className="station-card__art">
                    <Artwork artwork={resolveStationArtwork(station)} className="entity-card__art" size={168} />
                    <span className="station-card__badge" aria-hidden="true">
                      <Icon name="radio" size={14} />
                    </span>
                  </span>
                  <span className="entity-card__body">
                    <span className="entity-card__name">{station.name}</span>
                    <span className="entity-card__meta">{stationKindLabel(station)}</span>
                  </span>
                </button>
                {deleteStationById && (
                  <button
                    className="station-card__remove"
                    type="button"
                    title={`Remove ${station.name}`}
                    aria-label={`Remove ${station.name}`}
                    onClick={() => deleteStationById(station.id)}
                  >
                    <Icon name="close" size={12} />
                  </button>
                )}
              </div>
            ))}
          </div>
        </section>
      )}

      <Rail
        title="For you"
        subtitle="Built from what you actually play"
        icon="sparkle"
        decor="corner"
        isLoading={home.isLoadingForYou}
        tracks={home.forYou}
        artworkFor={artworkFor}
        onPlay={(track) => playFrom(track, home.forYou, "recommendation")}
        action={
          <button
            className="btn btn--icon btn--ghost"
            type="button"
            aria-label="Refresh recommendations"
            title="Refresh recommendations"
            onClick={home.refreshForYou}
            disabled={home.isLoadingForYou}
          >
            <Icon name="refresh" size={15} className={home.isLoadingForYou ? "icon--spin" : undefined} />
          </button>
        }
      />

      <Rail
        title="Jump back in"
        icon="clock"
        decor="ghost"
        isLoading={home.isLoading}
        tracks={home.recentlyPlayed}
        artworkFor={artworkFor}
        onPlay={(track) => playFrom(track, home.recentlyPlayed, "library")}
      />

      <Rail
        title="On repeat"
        subtitle="Your most played"
        icon="repeat"
        isLoading={home.isLoading}
        tracks={home.topPlayed}
        artworkFor={artworkFor}
        onPlay={(track) => playFrom(track, home.topPlayed, "library")}
        showCount
      />

      {playlists.length > 0 && (
        <section className="rail">
          <div className="section-head">
            <h2 className="section-head__title">Your playlists</h2>
          </div>

          <div className="rail__scroller scroll-x">
            {playlists.map((playlist) => (
              <Link
                key={playlist.id}
                to={buildPlaylistPath(playlist.id)}
                className="entity-card"
              >
                <Artwork
                  artwork={resolvePlaylistArtwork(playlist)}
                  className="entity-card__art"
                  size={168}
                />
                <span className="entity-card__body">
                  <span className="entity-card__name">{playlist.name}</span>
                  <span className="entity-card__meta">
                    {playlist.is_system ? "System playlist" : "Playlist"}
                  </span>
                </span>
              </Link>
            ))}
          </div>
        </section>
      )}

      {home.topGenres.length > 0 && (
        <section className="rail">
          <div className="section-head">
            <h2 className="section-head__title">Genres you play</h2>
            <Link className="section-head__link" to="/genres">
              All genres
            </Link>
          </div>

          <div className="genre-grid">
            {home.topGenres.slice(0, 8).map((genre, index) => (
              <Link
                key={genre.name}
                to={buildGenrePath(genre.name)}
                className={`genre-card genre-card--${(index % 10) + 1}`}
              >
                <span className="genre-card__rank">#{index + 1}</span>
                <span className="genre-card__title">{genre.name}</span>
                <span className="genre-card__meta">{genre.play_count} plays</span>
              </Link>
            ))}
          </div>
        </section>
      )}

      <div className="home__library-strip">
        <Link to="/tracks" className="home__library-stat">
          <span className="home__library-stat-value">{trackCount.toLocaleString()}</span>
          <span className="home__library-stat-label">tracks</span>
        </Link>
        <Link to="/artists" className="home__library-stat">
          <span className="home__library-stat-value">{artists.length.toLocaleString()}</span>
          <span className="home__library-stat-label">artists</span>
        </Link>
        <Link to="/albums" className="home__library-stat">
          <span className="home__library-stat-value">{albums.length.toLocaleString()}</span>
          <span className="home__library-stat-label">albums</span>
        </Link>
        <Link to="/insights" className="home__library-stat">
          <span className="home__library-stat-value">
            <Icon name="insights" size={20} />
          </span>
          <span className="home__library-stat-label">insights</span>
        </Link>
      </div>
    </div>
  );
}

/**
 * A horizontal shelf of track cards.
 *
 * A rail that can refresh keeps its cards while the new ones are fetched:
 * dimmed, not interactive, with the subtitle saying what is happening. The
 * skeleton is for the first load only, and it is the same twelve-card
 * scroller the cards use, so the row does not change size twice. A rail
 * with nothing to show and no way to refresh renders nothing; one with a
 * refresh button stays, and says so, rather than vanishing from the page.
 *
 * `decor` is what the season does to the rail while a calendar theme is
 * worn: "corner" rests a piece on the first cover and swaps the title's
 * icon for one of the season's; "ghost" is Halloween's, peeking over the
 * first cover.
 */
function Rail({ title, subtitle, icon, tracks, isLoading, artworkFor, onPlay, showCount, action, decor = null }) {
  const firstLoad = isLoading && tracks.length === 0;
  const refreshing = isLoading && tracks.length > 0;
  const decorated = Boolean(useSeasonKit()) && Boolean(decor);

  if (!isLoading && tracks.length === 0 && !action) {
    return null;
  }

  return (
    <section className="rail">
      <div className="section-head">
        <h2 className="section-head__title">
          {decorated && decor === "corner" ? <SeasonGlyph /> : icon && <Icon name={icon} size={16} />} {title}
        </h2>
        {(subtitle || refreshing) && (
          <span className="section-head__link" aria-live="polite">
            {refreshing ? "Picking new songs…" : subtitle}
          </span>
        )}
        {action}
      </div>

      {firstLoad ? (
        <CardGridSkeleton count={12} className="rail__scroller scroll-x" />
      ) : tracks.length === 0 ? (
        <p className="rail__empty">Nothing new to suggest yet. Keep listening and check back.</p>
      ) : (
        <div
          className={`rail__scroller scroll-x${refreshing ? " rail__scroller--refreshing" : ""}${decorated ? " rail__scroller--decorated" : ""}`}
          aria-busy={refreshing || undefined}
        >
          {tracks.map((track, index) => (
            <button
              key={track.id}
              className="entity-card"
              type="button"
              onClick={() => onPlay(track)}
            >
              {decorated && index === 0 ? (
                <span className="entity-card__art-wrap">
                  {decor === "ghost" && <SeasonGhost size={34} peek={22} tilt={8} className="season-ghost--card" />}
                  <Artwork artwork={artworkFor(track)} className="entity-card__art" size={168} />
                  {decor === "corner" && <SeasonCorner radius={8} scale={1.2} />}
                </span>
              ) : (
                <Artwork
                  artwork={artworkFor(track)}
                  className="entity-card__art"
                  size={168}
                />
              )}
              <span className="entity-card__body">
                <span className="entity-card__name">{track.title}</span>
                <span className="entity-card__meta">
                  {showCount && track.play_count
                    ? `${track.play_count} plays`
                    : creditLine(track)}
                </span>
              </span>
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
