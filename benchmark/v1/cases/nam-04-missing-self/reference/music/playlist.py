class Playlist:
    def __init__(self):
        self.songs = []

    def add(self, title, seconds):
        self.songs.append((title, seconds))

    def duration(self):
        return sum(seconds for _, seconds in self.songs)
