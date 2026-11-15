from music.playlist import Playlist


def test_duration():
    playlist = Playlist()
    playlist.add("a", 120)
    playlist.add("b", 95)
    assert playlist.duration() == 215
