import unittest

from waypoint.agent import _graph, run
from waypoint.browser import Link, NavigationError, Snapshot, checked_url
from waypoint.decisions import Decision, Verdict


class AgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_browser_demo_recovers_and_verifies(self):
        events = []
        result = await run("", "", 10, True, "", lambda kind, title, **fields: events.append((kind, fields)))
        self.assertEqual(result["status"], "achieved")
        self.assertEqual(result["steps"], 4)
        self.assertEqual(len(result["issues"]), 1)
        self.assertIn("HTTP 503", result["issues"][0])
        self.assertEqual(result["sources"][1]["quote"], "Minimum order: 40 units.")
        failure = next(index for index, (kind, _) in enumerate(events) if kind == "failure")
        self.assertTrue(any(
            kind == "open" and fields["url"].endswith("/cedar/ordering")
            for kind, fields in events[failure + 1:]
        ))

    async def test_browser_demo_stops_at_page_limit(self):
        result = await run("", "", 3, True, "", lambda *args, **fields: None)
        self.assertEqual(result["status"], "limit")
        self.assertEqual(result["steps"], 3)
        self.assertFalse(result.get("sources"))

    async def test_rejected_quote_is_replanned_and_cannot_mark_success(self):
        url = "https://supplier.example/"
        alternate = url + "ordering"

        class FakeBrowser:
            async def read(self, target):
                return Snapshot(target, "Supplier", "Visible text", [Link("Ordering", alternate)])

        class FalseVerifier:
            async def decide(self, goal, pages, links, errors):
                if len(pages) == 1 and errors:
                    return Decision(action="follow", link_index=0, answer="", detail="")
                return Decision(action="verify", link_index=-1, answer="Unsupported answer", detail="")

            async def verify(self, goal, answer, pages):
                return Verdict(achieved=True, detail="", evidence=["Missing quote"])

        graph = _graph("Find the minimum order", FakeBrowser(), FalseVerifier(), 2, lambda *args, **fields: None)
        state = await graph.ainvoke(
            {"next_url": url, "visited": [], "pages": [], "issues": [], "reviews": [], "steps": 0}
        )
        self.assertEqual(state["status"], "unverified")
        self.assertEqual(state["steps"], 2)
        self.assertFalse(state["sources"])

    def test_start_url_rejects_credentials_insecure_urls_and_ports(self):
        for url in ("http://example.com", "https://x@example.com/", "https://example.com:444/"):
            with self.subTest(url=url), self.assertRaises(NavigationError):
                checked_url(url)
