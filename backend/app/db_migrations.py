import logging

from sqlalchemy import inspect, text
from sqlalchemy.schema import CreateColumn

from app.db import Base, engine

logger = logging.getLogger(__name__)


def sync_model_columns():
    """Add columns the models declare but the database is missing.

    `create_all` only ever creates missing *tables* — it never alters an
    existing one. The hand-written migrations below cover that for SQLite,
    but they are PRAGMA-based and skipped entirely on PostgreSQL, so a column
    added to a model after an install migrated to Postgres would be selected
    by the ORM and not exist in the database. (That is exactly how
    users.temp_password_issued_at broke migrated installs.)

    This runs on every engine and is idempotent: it compares model metadata
    against the live schema and issues one ALTER TABLE ADD COLUMN per gap,
    letting SQLAlchemy render the type for the current dialect.

    A NOT NULL column with no server default cannot be added to a table that
    already has rows, so those are reported loudly and skipped rather than
    crashing the boot — declare such columns nullable, or give them a
    server_default, and they will apply cleanly here.
    """
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    added = 0

    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue  # create_all builds new tables complete

        existing_columns = {
            column["name"] for column in inspector.get_columns(table.name)
        }

        for column in table.columns:
            if column.name in existing_columns:
                continue

            if not column.nullable and column.server_default is None:
                logger.error(
                    "Cannot add %s.%s automatically: it is NOT NULL with no "
                    "server default. Give it a server_default or make it "
                    "nullable.",
                    table.name,
                    column.name,
                )
                continue

            # CreateColumn renders name + type + constraints for this dialect.
            column_ddl = CreateColumn(column).compile(dialect=engine.dialect)

            with engine.begin() as connection:
                connection.execute(
                    text(f'ALTER TABLE "{table.name}" ADD COLUMN {column_ddl}')
                )

            added += 1
            logger.info("Added missing column %s.%s", table.name, column.name)

    if added:
        logger.info("Schema sync added %s missing column(s)", added)


def _track_user_stats_has_track_id_unique_constraint(connection) -> bool:
    indexes = connection.execute(
        text("PRAGMA index_list(track_user_stats)")
    ).fetchall()

    for index in indexes:
        index_name = index[1]
        is_unique = bool(index[2])

        if not is_unique:
            continue

        index_columns = connection.execute(
            text(f"PRAGMA index_info({index_name})")
        ).fetchall()

        column_names = [column[2] for column in index_columns]

        if column_names == ["track_id"]:
            return True

    return False


def _rebuild_track_user_stats_table(connection):
    connection.execute(text("PRAGMA foreign_keys=off"))

    connection.execute(
        text(
            """
            DROP TABLE IF EXISTS track_user_stats_new
            """
        )
    )

    connection.execute(
        text(
            """
            CREATE TABLE track_user_stats_new (
                id INTEGER PRIMARY KEY,
                user_id INTEGER,
                track_id INTEGER NOT NULL,
                play_count INTEGER NOT NULL DEFAULT 0,
                skip_count INTEGER NOT NULL DEFAULT 0,
                completion_count INTEGER NOT NULL DEFAULT 0,
                like_count INTEGER NOT NULL DEFAULT 0,
                avg_completion_ratio REAL NOT NULL DEFAULT 0,
                replay_score REAL NOT NULL DEFAULT 0,
                playlist_add_count INTEGER NOT NULL DEFAULT 0,
                last_played_at DATETIME,
                updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(track_id) REFERENCES tracks(id) ON DELETE CASCADE,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
            """
        )
    )

    connection.execute(
        text(
            """
            INSERT INTO track_user_stats_new (
                id,
                user_id,
                track_id,
                play_count,
                skip_count,
                completion_count,
                like_count,
                avg_completion_ratio,
                replay_score,
                playlist_add_count,
                last_played_at,
                updated_at
            )
            SELECT
                id,
                COALESCE(user_id, 1),
                track_id,
                play_count,
                skip_count,
                completion_count,
                like_count,
                avg_completion_ratio,
                replay_score,
                playlist_add_count,
                last_played_at,
                updated_at
            FROM track_user_stats
            """
        )
    )

    connection.execute(text("DROP TABLE track_user_stats"))
    connection.execute(text("ALTER TABLE track_user_stats_new RENAME TO track_user_stats"))

    connection.execute(text("PRAGMA foreign_keys=on"))


def existing_index_names(table_name: str) -> set[str]:
    """Index names on a table, including expression indexes.

    SQLAlchemy's SQLite reflection skips expression-based indexes entirely,
    so `inspect().get_indexes()` never lists `ix_tracks_lower_artist` there.
    """
    with engine.connect() as connection:
        if engine.dialect.name == "sqlite":
            rows = connection.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = :table"),
                {"table": table_name},
            )
        elif engine.dialect.name == "postgresql":
            rows = connection.execute(
                text("SELECT indexname FROM pg_indexes WHERE tablename = :table"),
                {"table": table_name},
            )
        else:
            return {index["name"] for index in inspect(engine).get_indexes(table_name)}

        return {row[0] for row in rows}


def dedupe_playlist_tracks():
    """One row per (playlist, track), keeping the earliest.

    Older installs could hold the same track twice in a playlist (the add
    route checked and inserted in two steps). The unique index the model
    now declares cannot be created over them, so the extras go first.
    Idempotent and engine-neutral: a plain DELETE with a correlated MIN.
    """
    if "playlist_tracks" not in set(inspect(engine).get_table_names()):
        return
    with engine.begin() as connection:
        removed = connection.execute(
            text(
                "DELETE FROM playlist_tracks WHERE id NOT IN ("
                "SELECT MIN(id) FROM playlist_tracks GROUP BY playlist_id, track_id)"
            )
        ).rowcount
    if removed:
        logger.info("Removed %s duplicate playlist rows before indexing", removed)


def turn_playlists_newest_first():
    """Reverse every playlist once, so what was last added is at the top.

    Playlists used to append; from 2 Nov 2026 they insert at the top, and a
    list that was oldest-first below a newest-first head would read as a
    mess. Order was only ever insertion order (there is no reorder), so
    reversing loses nothing. Runs once per install, remembered in
    app_settings.playlists_newest_first (the settings row is made if the
    install has none yet).
    """
    from app.db import SessionLocal
    from app.models.app_setting import AppSetting

    tables = set(inspect(engine).get_table_names())
    if "playlist_tracks" not in tables or "app_settings" not in tables:
        return
    db = SessionLocal()
    try:
        settings = db.query(AppSetting).order_by(AppSetting.id.asc()).first()
        if settings is None:
            settings = AppSetting()
            db.add(settings)
            db.flush()
        if settings.playlists_newest_first:
            return
        playlists = [r[0] for r in db.execute(text("SELECT DISTINCT playlist_id FROM playlist_tracks"))]
        for playlist_id in playlists:
            rows = db.execute(
                text("SELECT id FROM playlist_tracks WHERE playlist_id = :p ORDER BY position ASC, id ASC"),
                {"p": playlist_id},
            ).fetchall()
            last = len(rows) - 1
            for index, (row_id,) in enumerate(rows):
                db.execute(text("UPDATE playlist_tracks SET position = :pos WHERE id = :id"), {"pos": last - index, "id": row_id})
        settings.playlists_newest_first = True
        db.commit()
        if playlists:
            logger.info("Turned %s playlists newest-first", len(playlists))
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.warning("Could not turn playlists newest-first; will try at the next boot", exc_info=True)
    finally:
        db.close()


def settle_credits_once():
    """Look the songs already in the library over for what every scan
    settles from 1 Jan 2027 on, without a file being opened.

    Which names joined by "&" are one act's ("Hale & Wren", where neither
    is named anywhere without the other) and which are two artists on one
    song: decided from the whole library (`library_grouping.keep_acts_whole`).
    Which names joined by a word ("Hale and Wren", "Hale x Wren") are two
    artists, because the library has one of them apart
    (`part_joined_names`). Who a title says a song is sung with, in the languages read since
    then ("con", "avec", "mit", "com": `credit_with_guests`). And how each
    song bills who is on it (`settle_billing`): the Artists list shows
    whoever a song or a record is theirs to, and leaves out the guests.
    Runs once per install, remembered in app_settings.credits_settled;
    every scan after it does the same.
    """
    from app.db import SessionLocal
    from app.models.app_setting import AppSetting
    from app.models.track_artist import TrackArtist
    from app.services.library_grouping import (
        adopt_spellings,
        credit_with_guests,
        settle_billing,
        settle_joined_names,
    )

    tables = set(inspect(engine).get_table_names())
    if not {"tracks", "track_artists", "app_settings"} <= tables:
        return
    db = SessionLocal()
    try:
        settings = db.query(AppSetting).order_by(AppSetting.id.asc()).first()
        if settings is None:
            settings = AppSetting()
            db.add(settings)
            db.flush()
        if settings.credits_settled:
            return
        names = settle_joined_names(db)
        # The names that wrote are spelled as the library spells them,
        # like any name a scan reads.
        adopt_spellings(db, names["ids"])
        # Who titles say songs are sung with, in the languages added with
        # this: the same pass every scan runs.
        sung_with = credit_with_guests(db)
        # Every song that credits more than one name is billed afresh,
        # whatever an older build settled: what a title says of a guest
        # is heard from this build on, as it is on every song a scan reads.
        several = [track_id for (track_id,) in db.query(TrackArtist.track_id).filter(TrackArtist.position > 0).distinct()]
        billed = settle_billing(db, several)
        settings.credits_settled = True
        db.commit()
        if names["joined"] or names["parted"] or sung_with["credits"] or billed:
            logger.info(
                "Joined the names of %s songs into the acts they are, parted %s names into the artists they join, "
                "credited %s artists songs are sung with, and settled who is billed on %s credits",
                names["joined"],
                names["parted"],
                sung_with["credits"],
                billed,
            )
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.warning("Could not settle the library's credits; will try at the next boot", exc_info=True)
    finally:
        db.close()


def credit_guests_once():
    """Give the songs already in the library the guests their titles name.

    From 31 Dec 2026 a song whose title credits someone ("Salt (feat. Ada
    Vale)") keeps that name among its credits; before, the words were taken
    off the title and the name was shown nowhere. Each row still holds its
    title tag whole, so the names are put back from there without a file
    being opened (`library_grouping.credit_title_guests`). Runs once per
    install, remembered in app_settings.title_guests_credited: every file
    read after it is credited as it is read. With it, once, what every
    scan does afterwards: whoever a title says a song is sung "with", where
    the library has that artist (`credit_with_guests`).
    """
    from app.db import SessionLocal
    from app.models.app_setting import AppSetting
    from app.services.library_grouping import credit_title_guests, credit_with_guests

    tables = set(inspect(engine).get_table_names())
    if not {"tracks", "track_artists", "app_settings"} <= tables:
        return
    db = SessionLocal()
    try:
        settings = db.query(AppSetting).order_by(AppSetting.id.asc()).first()
        if settings is None:
            settings = AppSetting()
            db.add(settings)
            db.flush()
        if settings.title_guests_credited:
            return
        done = credit_title_guests(db)
        # And whoever a title says a song is sung "with", where the library
        # has that artist (every scan does this too).
        sung_with = credit_with_guests(db)
        settings.title_guests_credited = True
        db.commit()
        if done["songs"] or sung_with["songs"]:
            logger.info(
                "Credited %s guests named in the titles of %s songs",
                done["credits"] + sung_with["credits"],
                done["songs"] + sung_with["songs"],
            )
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.warning("Could not credit the guests titles name; will try at the next boot", exc_info=True)
    finally:
        db.close()


# What Last.fm enrichment left in a database. Adjacent used Last.fm for
# genres, similar artists, similar tracks and scrobbling until November 2026,
# when it moved to MusicBrainz and ListenBrainz (services/music_data.py). This
# is the one place that still knows these names: it has to, to remove them
# from an install that is upgrading.
RETIRED_TABLES = ("track_lastfm_similarity", "artist_lastfm_similarity", "artist_lastfm_checks")
RETIRED_COLUMNS = {
    "tracks": ("lastfm_tags_enriched", "lastfm_checked_at"),
    "app_settings": (
        "lastfm_enrichment_enabled",
        "lastfm_enrichment_time",
        "lastfm_api_key",
        "lastfm_api_secret",
        "lastfm_username",
        "lastfm_session_key",
    ),
}
RETIRED_SOURCE = "lastfm"
RETIRED_JOB = "lastfm_enrichment"


def retire_previous_enrichment():
    """Take Last.fm out of a database that still has it. Runs at every boot
    and does nothing once it has run.

    In order, so that radio never goes dark and nothing a person did is lost:

    1. The similar-artist and similar-track rows are carried into the tables
       the map reads now, marked with where they came from. The music-data job
       replaces them as its own answers arrive and deletes what is left once
       it has finished a run (`music_data.remove_retired_rows`).
    2. Genre rows with no source are labelled, one track at a time, while
       the flag that helps tell them apart still exists (`_label_genre_rows`):
       a person's edit is recognised, marked as one and kept for good; a row
       that is the file's own tag (or a piece of it) is the file's; the rest
       is Last.fm's, and is marked for the same deletion.
    3. The old tables, the old columns and the stored key and session are
       dropped.
    """
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "tracks" not in tables:
        return
    old_tables = [name for name in RETIRED_TABLES if name in tables]
    old_columns = []
    for table, columns in RETIRED_COLUMNS.items():
        if table in tables:
            present = {column["name"] for column in inspector.get_columns(table)}
            old_columns += [(table, column) for column in columns if column in present]

    if old_tables or old_columns:
        try:
            _carry_similarity_rows(tables)
            if ("tracks", "lastfm_tags_enriched") in old_columns:
                _label_genre_rows()
            with engine.begin() as connection:
                for table in old_tables:
                    connection.execute(text(f"DROP TABLE {table}"))
                for table, column in old_columns:
                    connection.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))
                if "job_locks" in tables:
                    connection.execute(text("DELETE FROM job_locks WHERE job_name = :name"), {"name": RETIRED_JOB})
            logger.info("Last.fm retired: %s tables and %s columns dropped", len(old_tables), len(old_columns))
        except Exception:  # noqa: BLE001
            logger.warning("Could not finish retiring Last.fm; will try again at the next boot", exc_info=True)
            return

    # With the music-data job switched off nothing will replace the carried
    # rows, so they are not kept waiting for it.
    try:
        from app.db import SessionLocal
        from app.services import music_data

        enabled, _at = music_data.music_data_settings()
        if not enabled:
            db = SessionLocal()
            try:
                music_data.remove_retired_rows(db)
            finally:
                db.close()
    except Exception:  # noqa: BLE001
        logger.warning("Could not remove the carried-over rows", exc_info=True)


def _carry_similarity_rows(tables: set[str]) -> None:
    if not {"artist_similarity", "track_similarity"} <= tables:
        return
    with engine.begin() as connection:
        if "artist_lastfm_similarity" in tables and not connection.execute(text("SELECT 1 FROM artist_similarity LIMIT 1")).first():
            copied = connection.execute(
                text(
                    "INSERT INTO artist_similarity (source_artist_key, source_artist_name, similar_artist_key, "
                    "similar_artist_name, match_score, source_mbid, similar_mbid, source, updated_at) "
                    "SELECT source_artist_key, MAX(source_artist_name), similar_artist_key, MAX(similar_artist_name), "
                    "MAX(match_score), MAX(source_mbid), MAX(similar_mbid), :source, CURRENT_TIMESTAMP "
                    "FROM artist_lastfm_similarity GROUP BY source_artist_key, similar_artist_key"
                ),
                {"source": RETIRED_SOURCE},
            ).rowcount
            if copied:
                logger.info("Carried %s similar-artist rows into artist_similarity", copied)
        if "track_lastfm_similarity" in tables and not connection.execute(text("SELECT 1 FROM track_similarity LIMIT 1")).first():
            copied = connection.execute(
                text(
                    "INSERT INTO track_similarity (source_track_id, similar_track_id, match_score, source, updated_at) "
                    "SELECT source_track_id, similar_track_id, MAX(match_score), :source, CURRENT_TIMESTAMP "
                    "FROM track_lastfm_similarity "
                    "WHERE similar_track_id IS NOT NULL AND similar_track_id <> source_track_id "
                    "AND source_track_id IN (SELECT id FROM tracks) AND similar_track_id IN (SELECT id FROM tracks) "
                    "GROUP BY source_track_id, similar_track_id"
                ),
                {"source": RETIRED_SOURCE},
            ).rowcount
            if copied:
                logger.info("Carried %s similar-track rows into track_similarity", copied)


def _first_sourced_genre_id(connection) -> int | None:
    """The oldest genre row the scanner wrote with its source.

    Sources have been recorded since 1 November 2026: from then on the
    scanner writes "file" and enrichment wrote its own name. One writer did
    not name itself until 23 November: the track edit. So a row with no
    source that is newer than this one was written by an edit, whatever else
    is true of its track. Null when the library has not been scanned since
    sources were recorded, and then there is no such line to draw.
    """
    return connection.execute(text("SELECT MIN(id) FROM track_genres WHERE source = 'file'")).scalar()


def _label_genre_rows() -> None:
    """Give every genre row from before sources were recorded a source.

    A track's rows are a person's edit, kept and marked as one, when any of
    these holds: the track is already marked; one of its unlabelled rows is
    newer than the first row written with a source (only the track edit
    wrote unlabelled rows by then, and an edit replaces every row of its
    track); or enrichment never wrote to the track and it has a row that is
    not the file's own tag. Otherwise a row that is the file's tag, or a
    piece of it, is the file's, and the rest is what enrichment added.
    """
    from app.models.track_genre import GENRES_SET_BY_ADMIN
    from app.services.music_data import from_the_file

    labels: dict[str, list[int]] = {"file": [], RETIRED_SOURCE: [], GENRES_SET_BY_ADMIN: []}
    edited_tracks: list[int] = []
    with engine.connect() as connection:
        first_sourced = _first_sourced_genre_id(connection)
        rows = connection.execute(
            text(
                "SELECT g.id, g.track_id, g.genre, t.raw_genre, t.genres_set_by, t.lastfm_tags_enriched, g.source "
                "FROM track_genres g JOIN tracks t ON t.id = g.track_id "
                "WHERE g.source IS NULL OR g.source = 'legacy' ORDER BY g.track_id"
            )
        ).fetchall()
    by_track: dict[int, list] = {}
    for row in rows:
        by_track.setdefault(row[1], []).append(row)
    for track_id, track_rows in by_track.items():
        raw_genre, set_by, enriched = track_rows[0][3], track_rows[0][4], bool(track_rows[0][5])
        unexplained = [row for row in track_rows if not from_the_file(row[2], raw_genre)]
        written_by_an_edit = first_sourced is not None and any(row[6] is None and row[0] > first_sourced for row in track_rows)
        if set_by == GENRES_SET_BY_ADMIN or written_by_an_edit or (unexplained and not enriched):
            labels[GENRES_SET_BY_ADMIN] += [row[0] for row in track_rows]
            if set_by != GENRES_SET_BY_ADMIN:
                edited_tracks.append(track_id)
            continue
        for row in track_rows:
            labels["file" if from_the_file(row[2], raw_genre) else RETIRED_SOURCE].append(row[0])

    def in_chunks(ids: list[int], size: int = 500):
        for start in range(0, len(ids), size):
            yield ids[start : start + size]

    with engine.begin() as connection:
        for source, ids in labels.items():
            for chunk in in_chunks(ids):
                marks = ", ".join(f":id{i}" for i in range(len(chunk)))
                connection.execute(
                    text(f"UPDATE track_genres SET source = :source WHERE id IN ({marks})"),
                    {"source": source, **{f"id{i}": value for i, value in enumerate(chunk)}},
                )
        for chunk in in_chunks(edited_tracks):
            marks = ", ".join(f":id{i}" for i in range(len(chunk)))
            connection.execute(
                text(f"UPDATE tracks SET genres_set_by = :who WHERE id IN ({marks})"),
                {"who": GENRES_SET_BY_ADMIN, **{f"id{i}": value for i, value in enumerate(chunk)}},
            )
    if rows:
        logger.info(
            "Genre rows labelled: %s the file's, %s to be replaced, %s set by hand on %s tracks",
            len(labels["file"]), len(labels[RETIRED_SOURCE]), len(labels[GENRES_SET_BY_ADMIN]), len(edited_tracks),
        )


def sync_model_indexes():
    """Create any index the models declare that the database lacks.

    `create_all` builds indexes only with new tables. Every index used to be
    declared a second time as SQLite DDL in the runner below, which never
    runs on Postgres — so a migrated install had none of the expression
    indexes the track list sorts on. Idempotent, by index name.
    """
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    created = 0

    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue

        existing = existing_index_names(table.name)

        for index in table.indexes:
            if not index.name or index.name in existing:
                continue
            try:
                index.create(bind=engine, checkfirst=False)
                created += 1
            except Exception:  # noqa: BLE001
                logger.warning("Could not create index %s", index.name, exc_info=True)

    if created:
        logger.info("Created %s missing indexes", created)


def run_simple_migrations():
    # This runner is the SQLite catch-up path: it is built entirely on PRAGMA
    # introspection and exists to bring long-lived app.db files up to what the
    # models describe. A Postgres schema is always born complete from
    # Base.metadata.create_all at migration time, so it never needs any of
    # this — and future schema changes for Postgres must be handled engine-
    # neutrally, not added here.
    if engine.dialect.name != "sqlite":
        return

    with engine.begin() as connection:
        existing_tables = connection.execute(
            text("SELECT name FROM sqlite_master WHERE type='table'")
        ).fetchall()
        existing_table_names = {table[0] for table in existing_tables}

        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_users_username
                ON users(username)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_users_role
                ON users(role)
                """
            )
        )

        playlist_columns = connection.execute(
            text("PRAGMA table_info(playlists)")
        ).fetchall()
        playlist_column_names = {column[1] for column in playlist_columns}

        if "user_id" not in playlist_column_names:
            connection.execute(text("ALTER TABLE playlists ADD COLUMN user_id INTEGER"))

        if "artwork_path" not in playlist_column_names:
            connection.execute(text("ALTER TABLE playlists ADD COLUMN artwork_path TEXT"))

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_playlists_user_id
                ON playlists(user_id)
                """
            )
        )

        track_columns = connection.execute(
            text("PRAGMA table_info(tracks)")
        ).fetchall()
        track_column_names = {column[1] for column in track_columns}

        if "raw_title" not in track_column_names:
            connection.execute(text("ALTER TABLE tracks ADD COLUMN raw_title TEXT"))

        if "raw_artist" not in track_column_names:
            connection.execute(text("ALTER TABLE tracks ADD COLUMN raw_artist TEXT"))

        if "raw_album" not in track_column_names:
            connection.execute(text("ALTER TABLE tracks ADD COLUMN raw_album TEXT"))

        if "genre" not in track_column_names:
            connection.execute(text("ALTER TABLE tracks ADD COLUMN genre TEXT"))

        if "raw_genre" not in track_column_names:
            connection.execute(text("ALTER TABLE tracks ADD COLUMN raw_genre TEXT"))

        if "musicbrainz_recording_id" not in track_column_names:
            connection.execute(text("ALTER TABLE tracks ADD COLUMN musicbrainz_recording_id TEXT"))

        if "duration_seconds" not in track_column_names:
            connection.execute(text("ALTER TABLE tracks ADD COLUMN duration_seconds REAL"))

        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS track_artists (
                    id INTEGER PRIMARY KEY,
                    track_id INTEGER NOT NULL,
                    artist_name TEXT NOT NULL,
                    position INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY(track_id) REFERENCES tracks(id) ON DELETE CASCADE
                )
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_track_artist_pair
                ON track_artists(track_id, artist_name)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_track_artists_track_id
                ON track_artists(track_id)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_track_artists_artist_name
                ON track_artists(artist_name)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS track_genres (
                    id INTEGER PRIMARY KEY,
                    track_id INTEGER NOT NULL,
                    genre TEXT NOT NULL,
                    FOREIGN KEY(track_id) REFERENCES tracks(id) ON DELETE CASCADE,
                    CONSTRAINT uq_track_genre_pair UNIQUE (track_id, genre)
                )
                """
            )
        )

        # Genre retrieval works backwards from families to an IN-query over
        # genre strings; both columns need an index for that to be cheap.
        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_track_genres_genre
                ON track_genres(genre)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_tracks_genre
                ON tracks(genre)
                """
            )
        )

        # Recommendation evaluation history — one row per offline eval run so
        # tuning changes can be compared over time.
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS recommendation_eval_runs (
                    id INTEGER PRIMARY KEY,
                    kind TEXT NOT NULL,
                    params_json TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS track_cooccurrence (
                    id INTEGER PRIMARY KEY,
                    track_a_id INTEGER NOT NULL,
                    track_b_id INTEGER NOT NULL,
                    cooccurrence_count INTEGER NOT NULL DEFAULT 0,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(track_a_id) REFERENCES tracks(id) ON DELETE CASCADE,
                    FOREIGN KEY(track_b_id) REFERENCES tracks(id) ON DELETE CASCADE,
                    CONSTRAINT uq_track_cooccurrence_pair UNIQUE (track_a_id, track_b_id)
                )
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_track_cooccurrence_track_a_id
                ON track_cooccurrence(track_a_id)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_track_cooccurrence_track_b_id
                ON track_cooccurrence(track_b_id)
                """
            )
        )

        job_lock_columns = connection.execute(
            text("PRAGMA table_info(job_locks)")
        ).fetchall()
        job_lock_column_names = {column[1] for column in job_lock_columns}

        if "started_at" not in job_lock_column_names:
            connection.execute(text("ALTER TABLE job_locks ADD COLUMN started_at DATETIME"))

        app_settings_columns = connection.execute(
            text("PRAGMA table_info(app_settings)")
        ).fetchall()
        app_settings_column_names = {column[1] for column in app_settings_columns}

        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS listening_events (
                    id INTEGER PRIMARY KEY,
                    user_id INTEGER,
                    track_id INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    source_type TEXT,
                    source_id INTEGER,
                    position_seconds REAL,
                    duration_seconds REAL,
                    session_id TEXT,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(track_id) REFERENCES tracks(id) ON DELETE CASCADE,
                    FOREIGN KEY(user_id) REFERENCES users(id)
                )
                """
            )
        )

        listening_event_columns = connection.execute(
            text("PRAGMA table_info(listening_events)")
        ).fetchall()
        listening_event_column_names = {column[1] for column in listening_event_columns}

        if "user_id" not in listening_event_column_names:
            connection.execute(text("ALTER TABLE listening_events ADD COLUMN user_id INTEGER"))

        # Events recorded before the user_id column existed belong to the
        # first admin (single-user era); NULLs are invisible to every stat.
        connection.execute(
            text(
                """
                UPDATE listening_events
                SET user_id = (SELECT MIN(id) FROM users WHERE role = 'admin')
                WHERE user_id IS NULL
                  AND EXISTS (SELECT 1 FROM users WHERE role = 'admin')
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_listening_events_track_id
                ON listening_events(track_id)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_listening_events_user_id
                ON listening_events(user_id)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_listening_events_event_type
                ON listening_events(event_type)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_listening_events_session_id
                ON listening_events(session_id)
                """
            )
        )

        # Stats queries filter by user and event type and then group or order
        # by time; SQLite uses one index per table access, so the single-column
        # indexes above degrade into scans as the event log grows.
        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_listening_events_user_type_time
                ON listening_events(user_id, event_type, created_at)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_listening_events_track_type
                ON listening_events(track_id, event_type)
                """
            )
        )

        # The track list always sorts on lower(column); expression indexes let
        # those ORDER BY and section-jump count queries walk an index instead
        # of sorting 36k rows per request.
        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_tracks_lower_artist
                ON tracks(lower(artist))
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_tracks_lower_album
                ON tracks(lower(album))
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_tracks_lower_title
                ON tracks(lower(title))
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS track_user_stats (
                    id INTEGER PRIMARY KEY,
                    user_id INTEGER,
                    track_id INTEGER NOT NULL,
                    play_count INTEGER NOT NULL DEFAULT 0,
                    skip_count INTEGER NOT NULL DEFAULT 0,
                    completion_count INTEGER NOT NULL DEFAULT 0,
                    like_count INTEGER NOT NULL DEFAULT 0,
                    avg_completion_ratio REAL NOT NULL DEFAULT 0,
                    replay_score REAL NOT NULL DEFAULT 0,
                    playlist_add_count INTEGER NOT NULL DEFAULT 0,
                    last_played_at DATETIME,
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(track_id) REFERENCES tracks(id) ON DELETE CASCADE,
                    FOREIGN KEY(user_id) REFERENCES users(id)
                )
                """
            )
        )

        track_user_stats_columns = connection.execute(
            text("PRAGMA table_info(track_user_stats)")
        ).fetchall()
        track_user_stats_column_names = {column[1] for column in track_user_stats_columns}

        if "user_id" not in track_user_stats_column_names:
            connection.execute(text("ALTER TABLE track_user_stats ADD COLUMN user_id INTEGER"))

        if _track_user_stats_has_track_id_unique_constraint(connection):
            _rebuild_track_user_stats_table(connection)

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_track_user_stats_track_id
                ON track_user_stats(track_id)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_track_user_stats_user_id
                ON track_user_stats(user_id)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_track_user_stats_user_track
                ON track_user_stats(user_id, track_id)
                """
            )
        )

        playback_session_columns = connection.execute(
            text("PRAGMA table_info(playback_sessions)")
        ).fetchall()
        playback_session_column_names = {column[1] for column in playback_session_columns}

        if "user_id" not in playback_session_column_names:
            connection.execute(text("ALTER TABLE playback_sessions ADD COLUMN user_id INTEGER"))

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_playback_sessions_user_id
                ON playback_sessions(user_id)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_playback_sessions_user_id
                ON playback_sessions(user_id)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS artist_artwork (
                    id INTEGER PRIMARY KEY,
                    artist_name TEXT NOT NULL,
                    artist_key TEXT NOT NULL UNIQUE,
                    artwork_path TEXT
                )
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_artist_artwork_artist_key
                ON artist_artwork(artist_key)
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS album_artwork (
                    id INTEGER PRIMARY KEY,
                    album_name TEXT NOT NULL,
                    album_key TEXT NOT NULL UNIQUE,
                    artwork_path TEXT
                )
                """
            )
        )

        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_album_artwork_album_key
                ON album_artwork(album_key)
                """
            )
        )

        user_columns = connection.execute(
            text("PRAGMA table_info(users)")
        ).fetchall()
        user_column_names = {column[1] for column in user_columns}

        if "recovery_codes_hashes" not in user_column_names:
            connection.execute(text("ALTER TABLE users ADD COLUMN recovery_codes_hashes TEXT"))

        if "must_change_password" not in user_column_names:
            connection.execute(
                text(
                    "ALTER TABLE users ADD COLUMN must_change_password "
                    "BOOLEAN NOT NULL DEFAULT 0"
                )
            )

        if "temp_password_issued_at" not in user_column_names:
            connection.execute(
                text("ALTER TABLE users ADD COLUMN temp_password_issued_at DATETIME")
            )