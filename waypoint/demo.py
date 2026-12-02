"""A synthetic supplier directory whose primary spec link returns HTTP 503."""

import httpx

START_URL = "https://northstar.example/"
GOAL = "Find a fixture supplier with a minimum order of 50 units or fewer and a lead time under 10 business days."

PAGES = {
    "/": (200, "<h1>Northstar Supplier Directory</h1><p>Explore our fixture suppliers.</p>"
          '<a href="/fixtures">Fixture suppliers</a>'),
    "/fixtures": (200, "<h1>Fixture suppliers</h1>"
                  '<a href="/cedar/specs">Cedar Works specification sheet</a><br>'
                  '<a href="/cedar/ordering">Cedar Works ordering guide</a><br>'
                  '<a href="/summit/ordering">Summit Assembly ordering guide</a>'),
    "/cedar/specs": (503, "<h1>Service unavailable</h1>"),
    "/cedar/ordering": (200, "<h1>Cedar Works ordering guide</h1>"
                        "<p>Minimum order: 40 units.</p><p>Lead time: 8 business days.</p>"),
    "/summit/ordering": (200, "<h1>Summit Assembly ordering guide</h1>"
                         "<p>Minimum order: 120 units.</p><p>Lead time: 12 business days.</p>"),
}


def respond(request: httpx.Request) -> httpx.Response:
    status, content = PAGES.get(request.url.path, (404, "<h1>Page unavailable</h1>"))
    return httpx.Response(status, text=content, headers={"content-type": "text/html; charset=utf-8"})
