// A server match's score table, clock, notices and end-of-round screen.
// Python pushes setNetScore({...}) (engine/ui/net_score_panel.py). Player
// names come from the network: textContent only, never innerHTML.

function netScoreEl(tag, cls, text) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined && text !== null) el.textContent = text;
  return el;
}

function netScoreTable(state) {
  const table = netScoreEl("table", "net-score__table");
  const head = netScoreEl("tr");
  const columns = ["Player", "Kills", "Deaths", "Score"];
  if (state.teams) columns.splice(1, 0, "Team");
  columns.forEach(c => head.appendChild(netScoreEl("th", "", c)));
  table.appendChild(head);
  state.rows.forEach(r => {
    const tr = netScoreEl("tr", (r.me ? "is-me " : "") + (r.left ? "is-left" : ""));
    const cells = [r.name, r.kills, r.deaths, r.score];
    if (state.teams) cells.splice(1, 0, r.team === null ? "-" : r.team + 1);
    cells.forEach(c => tr.appendChild(netScoreEl("td", "", c)));
    table.appendChild(tr);
  });
  return table;
}

function netScoreBox(cls, state) {
  const box = netScoreEl("div", cls);
  const head = [state.clock ? "Time " + state.clock : null, state.limit]
    .filter(Boolean).join("   ");
  if (head) box.appendChild(netScoreEl("div", "net-score__head", head));
  (state.teams || []).forEach(t => box.appendChild(netScoreEl(
    "div", "net-score__team" + (t.mine ? " is-me" : ""),
    t.name + ": " + t.score + " points, " + t.kills + " kills")));
  box.appendChild(netScoreTable(state));
  return box;
}

function setNetScore(state) {
  const root = document.getElementById("net-score");
  if (!root) return;
  root.textContent = "";
  if (!state || !state.on) return;
  if (state.story) {                    // no table, and no next round
    if (state.over) {
      const box = netScoreEl("div", "net-score__end");
      box.appendChild(netScoreEl("div", "net-score__title", state.over));
      root.appendChild(box);
    }
  } else if (state.over) {
    const box = netScoreBox("net-score__end", state);
    box.insertBefore(netScoreEl("div", "net-score__title", state.over),
                     box.firstChild);
    box.appendChild(netScoreEl("div", "net-score__wait",
                               "Waiting for the next round"));
    root.appendChild(box);
  } else {
    root.appendChild(netScoreBox("net-score__strip", state));
  }
  const feed = netScoreEl("div", "net-score__feed");
  state.notices.forEach(n => feed.appendChild(netScoreEl("div", "", n)));
  root.appendChild(feed);
}
