from sqlalchemy import Boolean, Column, Integer, String, false, true

from app.db import Base


class AppSetting(Base):
    __tablename__ = "app_settings"

    id = Column(Integer, primary_key=True, index=True)
    cleanup_enabled = Column(Boolean, nullable=False, default=False)
    cleanup_time = Column(String, nullable=True)
    scan_enabled = Column(Boolean, nullable=False, default=False)
    scan_time = Column(String, nullable=True)
    # Set once the existing playlists were turned newest-first (2 Nov 2026);
    # nullable so older installs gain the column at boot and the turn runs.
    playlists_newest_first = Column(Boolean, nullable=True)
    # Set once the "keeps company" table has been rebuilt without the
    # liked-songs playlist in it (see main._rebuild_company_without_liked).
    company_without_liked = Column(Boolean, nullable=True)
    # Set once the songs already in the library were given the guests
    # their titles name (31 Dec 2026; see db_migrations.credit_guests_once).
    title_guests_credited = Column(Boolean, nullable=True)
    # Set once the songs already in the library were looked over for the
    # names that are one act's ("Hale & Wren") and for who is billed on
    # each (1 Jan 2027; see db_migrations.settle_credits_once).
    credits_settled = Column(Boolean, nullable=True)
    # Watch the music folder and import new files as they land (2 Nov 2026).
    # NOT NULL with a server default, so installs from before it gain the
    # column at boot without a rewrite.
    watch_enabled = Column(Boolean, nullable=False, default=False, server_default=false())
    # Produce lyrics on this server (timing for known words, words from the
    # audio) — an admin switch, off by default; the model and a nightly time.
    lyrics_generation_enabled = Column(Boolean, nullable=False, default=False, server_default=false())
    lyrics_model = Column(String, nullable=True)
    lyrics_time = Column(String, nullable=True)
    # Listen to the library for radio: sound profiles and vocal/language
    # flags (services/audio_analysis.py). On by default; cheap, local, and
    # the one thing the map cannot get from tags.
    audio_analysis_enabled = Column(Boolean, nullable=False, default=True, server_default=true())
    audio_analysis_time = Column(String, nullable=True)
    # Genres, similar artists and similar tracks from ListenBrainz and
    # MusicBrainz (services/music_data.py). On by default: it needs no key
    # and no account, and it is what radio and the recommender stand on.
    music_data_enabled = Column(Boolean, nullable=False, default=True, server_default=true())
    # Ask MusicBrainz about what the files do not say (no title, no artist,
    # no year) and fill it in where the answer leaves no doubt
    # (services/metadata_lookup.py). Off by default: it sends the names of
    # the albums and artists it asks about.
    lookup_enabled = Column(Boolean, nullable=False, default=False, server_default=false())
    music_data_time = Column(String, nullable=True)
