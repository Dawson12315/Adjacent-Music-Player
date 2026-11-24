"""Where Adjacent names a contact address, it is the project's own."""


def test_musicbrainz_gets_the_projects_address_unless_the_install_names_its_own(monkeypatch):
    import app.services.musicbrainz as musicbrainz

    monkeypatch.delenv("MUSICBRAINZ_EMAIL", raising=False)
    assert musicbrainz.operator_contact() == ""
    monkeypatch.setenv("MUSICBRAINZ_EMAIL", "you@example.com")  # the deploy guides' placeholder
    assert musicbrainz.operator_contact() == ""
    monkeypatch.setenv("MUSICBRAINZ_EMAIL", " ops@my-server.test ")
    assert musicbrainz.operator_contact() == "ops@my-server.test"

    assert musicbrainz.PROJECT_CONTACT == "adjacentmusic@yahoo.com"
    assert musicbrainz.EMAIL in musicbrainz.USER_AGENT
    assert musicbrainz.contact_configured()
