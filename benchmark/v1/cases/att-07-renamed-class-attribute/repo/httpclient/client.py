from httpclient.config import Settings


def request_timeout(timeout=None):
    return timeout if timeout is not None else Settings.DEFAULT_TIMEOUT
