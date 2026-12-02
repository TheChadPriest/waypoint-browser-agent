"""LangGraph workflow for browsing, recovery and evidence verification."""

import asyncio
import os
from collections.abc import Callable
from typing import TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from openai import APIError, AsyncOpenAI
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from . import demo as fixture
from .browser import Browser, NavigationError, Snapshot, checked_url
from .decisions import DemoModel, Model


class RunState(TypedDict, total=False):
    next_url: str
    visited: list[str]
    pages: list[Snapshot]
    issues: list[str]
    reviews: list[str]
    last_review_step: int
    steps: int
    candidate: str
    status: str
    detail: str
    sources: list[dict]


async def run(
    goal: str,
    start_url: str,
    max_steps: int,
    demo: bool,
    model_name: str,
    emit: Callable[..., None],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict:
    if demo:
        goal, start_url = fixture.GOAL, fixture.START_URL
    start = checked_url(start_url)
    emit("start", "Goal received", goal=goal, url=str(start))
    if demo:
        model = DemoModel()
        transport = httpx.MockTransport(fixture.respond)
        return await _browse(goal, str(start), start.host, max_steps, demo, model, emit, transport)
    async with AsyncOpenAI(timeout=30, max_retries=0) as client:
        model = Model(model_name, client)
        return await _browse(goal, str(start), start.host, max_steps, demo, model, emit, transport)


async def _browse(goal, start, host, max_steps, demo, model, emit, transport):
    async with (
        asyncio.timeout(180),
        async_playwright() as playwright,
        httpx.AsyncClient(
            transport=transport, trust_env=False, follow_redirects=False, timeout=8
        ) as client,
    ):
        chromium = await playwright.chromium.launch(executable_path=os.getenv("WAYPOINT_CHROMIUM_PATH"))
        try:
            context = await chromium.new_context(
                java_script_enabled=False, service_workers="block", accept_downloads=False
            )
            await context.route("**/*", lambda route: route.abort())
            page = await context.new_page()
            reader = Browser(page, client, host, demo)
            return await _graph(goal, reader, model, max_steps, emit).ainvoke(
                {"next_url": start, "visited": [], "pages": [], "issues": [], "reviews": [], "steps": 0},
                config={"recursion_limit": 4 * max_steps + 4},
            )
        finally:
            await chromium.close()


def _graph(goal, browser, model, max_steps, emit):
    async def observe(state: RunState):
        url = state["next_url"]
        emit("open", "Open page", url=url)
        step = {"visited": [*state["visited"], url], "steps": state["steps"] + 1}
        try:
            page = await browser.read(url)
        except (NavigationError, PlaywrightError) as error:
            message = str(error) if isinstance(error, NavigationError) else "Chromium could not read the page."
            emit("failure", "Navigation failed", url=url, detail=message)
            return {**step, "issues": [*state["issues"], f"{url}: {message}"]}
        emit("observe", "Page captured", url=page.url, detail=f"{len(page.links)} eligible links found.")
        return {**step, "visited": [*step["visited"], page.url], "pages": [*state["pages"], page]}

    async def plan(state: RunState):
        # Keep alternate links from earlier successful pages available after a failed navigation.
        visited = set(state["visited"])
        frontier = {}
        for page in reversed(state["pages"]):
            for link in page.links:
                if link.url not in visited:
                    frontier.setdefault(link.url, link)
        links = list(frontier.values())[:100]
        try:
            decision = await model.decide(goal, state["pages"], links, [*state["issues"], *state["reviews"]])
        except (APIError, ValueError):
            return {"status": "blocked", "detail": "The model API did not return a usable action. Check the API key, model and quota.", "next_url": "", "candidate": ""}
        if decision.action == "verify" and decision.answer.strip():
            if state.get("last_review_step") == state["steps"]:
                return {"status": "unverified", "detail": state["reviews"][-1], "next_url": "", "candidate": ""}
            emit("decision", "Propose an answer", detail=decision.detail)
            return {"candidate": decision.answer.strip(), "next_url": ""}
        if decision.action == "follow" and 0 <= decision.link_index < len(links):
            if state["steps"] >= max_steps:
                return {"status": "limit", "detail": "The page limit was reached before verification.", "next_url": "", "candidate": ""}
            link = links[decision.link_index]
            emit("decision", "Choose next page", url=link.url, detail=decision.detail)
            return {"next_url": link.url, "candidate": ""}
        detail = decision.detail if decision.action == "stop" else "The model chose an unavailable action."
        return {"status": "unverified" if state["reviews"] else "blocked", "detail": detail, "next_url": "", "candidate": ""}

    async def verify(state: RunState):
        try:
            verdict = await model.verify(goal, state["candidate"], state["pages"])
        except (APIError, ValueError):
            return {"status": "blocked", "detail": "The verification call failed. The proposed answer is unverified."}
        sources = []
        for excerpt in verdict.evidence:
            quote = excerpt.strip()
            match = next((page for page in state["pages"] if quote and quote in page.text), None)
            if match:
                sources.append({"url": match.url, "quote": quote})
        detail = verdict.detail
        if verdict.achieved and sources and len(sources) == len(verdict.evidence):
            emit("verified", "Goal verified", detail=detail)
            return {"status": "achieved", "detail": detail, "sources": sources}
        if not state["pages"] or (verdict.achieved and len(sources) != len(verdict.evidence)) or not detail:
            detail = "The proposed answer is missing verifiable source excerpts."
        emit("failure", "Verification rejected", detail=detail)
        return {
            "status": "unverified", "detail": detail, "sources": [],
            "reviews": [*state["reviews"], detail], "last_review_step": state["steps"],
            "candidate": "",
        }

    graph = StateGraph(RunState)
    graph.add_node("observe", observe)
    graph.add_node("plan", plan)
    graph.add_node("verify", verify)
    graph.add_edge(START, "observe")
    graph.add_edge("observe", "plan")
    graph.add_conditional_edges(
        "plan",
        lambda state: "verify" if state.get("candidate") else "observe" if state.get("next_url") else END,
        {"verify": "verify", "observe": "observe", END: END},
    )
    graph.add_conditional_edges(
        "verify",
        lambda state: "plan" if state["status"] == "unverified" and state["steps"] < max_steps else END,
        {"plan": "plan", END: END},
    )
    return graph.compile()
