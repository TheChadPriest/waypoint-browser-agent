const byId = (id) => document.getElementById(id);
const form = byId("run-form");
const status = byId("status");
const events = byId("events");
const result = byId("result");
const buttons = [byId("live"), byId("demo")];
const statusLabels = { achieved: "Verified", blocked: "Blocked", limit: "Page limit", unverified: "Unverified" };

function setStatus(label, kind = "") {
  status.textContent = label;
  status.dataset.kind = kind;
}

function element(tag, text, cssClass) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (cssClass) node.className = cssClass;
  return node;
}

function display(event, demo) {
  if (event.kind === "result") {
    setStatus(statusLabels[event.status] || "Incomplete", event.status);
    byId("result-title").textContent = event.title;
    byId("answer").textContent = event.answer || "";
    byId("reason").textContent = event.detail || "";
    byId("sources").replaceChildren();
    for (const source of event.sources || []) {
      const item = element("li", "");
      item.append(element("q", source.quote));
      const url = new URL(source.url);
      if (!demo && url.protocol === "https:") {
        const link = element("a", url.href, "url");
        link.href = url.href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        item.append(link);
      } else {
        item.append(element("span", url.href, "url"));
      }
      byId("sources").append(item);
    }
    result.hidden = false;
    return;
  }

  const item = element("li", "", "event");
  item.dataset.kind = event.kind;
  item.append(element("strong", event.title));
  if (event.goal) item.append(element("p", event.goal));
  if (event.detail) item.append(element("p", event.detail));
  if (event.url) item.append(element("span", event.url, "url"));
  events.append(item);
}

async function start(demo) {
  for (const button of buttons) button.disabled = true;
  byId("empty").hidden = true;
  result.hidden = true;
  events.replaceChildren();
  setStatus("Running", "running");

  try {
    const response = await fetch("/run", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Waypoint": "run" },
      body: JSON.stringify({
        demo,
        goal: byId("goal").value,
        url: byId("url").value,
        steps: demo ? 10 : byId("steps").valueAsNumber,
      }),
    });
    if (!response.ok) {
      throw new Error(response.status === 409 ? "A run is already active in another tab." : "The server rejected the request.");
    }

    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let pending = "";
    let completed = false;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      pending += value;
      const lines = pending.split("\n");
      pending = lines.pop();
      for (const line of lines) {
        if (!line) continue;
        const event = JSON.parse(line);
        display(event, demo);
        if (event.kind === "result") completed = true;
      }
    }
    if (!completed) throw new Error("The connection closed before the run completed.");
  } catch (error) {
    display({ kind: "result", status: "blocked", title: "Run interrupted", detail: error.message }, demo);
  } finally {
    for (const button of buttons) button.disabled = false;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  start(false);
});
byId("demo").addEventListener("click", () => start(true));
