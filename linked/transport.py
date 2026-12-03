"""Desk transport that keeps the screen client for A's booth.

The desk needs two upstream clients: the announcement screen for display
delivery, and the temporary booth for receipt lookups.  ``LinkedTransport``
wraps a booth client and delegates screen routes back to the screen client.
"""


class LinkedTransport:
    def __init__(self, screen, booth):
        self.screen = screen
        self.booth = booth

    def request(self, method, path, body=None):
        if path.startswith('/booth-returns/'):
            return self.booth.request(method, path, body)
        return self.screen.request(method, path, body)

    def request_raw(self, method, path, body=None):
        if path.startswith('/booth-returns/'):
            return self.booth.request_raw(method, path, body)
        return self.screen.request_raw(method, path, body)
