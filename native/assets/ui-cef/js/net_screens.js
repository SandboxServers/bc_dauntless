// The multiplayer screens: "Join Server" (engine/ui/join_server_panel.py) and
// the ship choice after a loss (engine/ui/ship_choice_panel.py). The page only
// draws what Python sends and reports clicks and typing back.

function netShipButtons(holder, panel, ships, selected) {
    holder.textContent = '';
    ships.forEach(function (ship) {
        var button = document.createElement('button');
        button.type = 'button';
        button.className = 'net-ship' + (ship[0] === selected ? ' net-ship--on' : '');
        button.textContent = ship[1];
        button.onclick = function () {
            dauntlessEvent(panel + '/ship:' + ship[0]);
        };
        holder.appendChild(button);
    });
}

// The server lists. Every word of a row is some server's: textContent only.
var netRowsShown = '';

function netServerRows(browse, address) {
    var holder = document.getElementById('js-rows');
    var picked = browse.rows.filter(function (r) { return r.id === address; })[0];
    document.getElementById('js-detail').textContent = picked ? picked.detail : '';
    var shown = JSON.stringify([browse.rows, address]);
    // Rows are only remade when they change, so a click is not lost.
    if (shown === netRowsShown) { return; }
    netRowsShown = shown;
    holder.textContent = '';
    browse.rows.forEach(function (server) {
        var line = document.createElement('button');
        line.type = 'button';
        line.className = 'net-row' + (server.id === address ? ' net-row--on' : '');
        [server.name, server.type, server.map, server.players, server.ping,
         server.password ? 'Yes' : '', server.version].forEach(function (value) {
            var cell = document.createElement('span');
            cell.textContent = value;
            line.appendChild(cell);
        });
        line.onclick = function () {
            dauntlessEvent('join-server/pick:' + server.id);
        };
        holder.appendChild(line);
    });
}

function netBrowse(browse, address) {
    var tabs = document.getElementById('js-tabs');
    var list = document.getElementById('js-browse');
    tabs.style.display = browse ? 'flex' : 'none';
    var open = browse && browse.tab !== 'direct';
    list.style.display = open ? 'block' : 'none';
    if (!browse) { return; }
    Array.prototype.forEach.call(tabs.children, function (tab) {
        tab.className = tab.getAttribute('data-tab') === browse.tab ? 'net-tab--on' : '';
    });
    if (!open) { return; }
    Array.prototype.forEach.call(document.getElementById('js-heads').children, function (head) {
        head.className = head.getAttribute('data-sort') === browse.sort ? 'net-sort--on' : '';
    });
    netServerRows(browse, address);
    document.getElementById('js-list-status').textContent = browse.status;
}

function setJoinServer(payload) {
    var root = document.getElementById('join-server');
    if (!root) { return; }
    if (!payload) { root.style.display = 'none'; return; }
    ['address', 'name', 'password'].forEach(function (field) {
        var input = document.getElementById('js-' + field);
        // Never overwrite what is being typed.
        if (input !== document.activeElement) { input.value = payload[field]; }
        input.disabled = payload.connecting;
        input.oninput = function () {
            dauntlessEvent('join-server/set:' + field + ':' +
                           encodeURIComponent(input.value));
        };
    });
    netBrowse(payload.browse, payload.address);
    netShipButtons(document.getElementById('js-ships'), 'join-server',
                   payload.ships, payload.ship);
    var status = document.getElementById('js-status');
    status.textContent = payload.connecting ? 'Connecting…' : payload.error;
    status.className = 'net-status' + (payload.connecting ? '' : ' net-status--bad');
    document.getElementById('js-join').disabled = payload.connecting;
    root.style.display = 'flex';
}

function setNextShip(payload) {
    var root = document.getElementById('next-ship');
    if (!root) { return; }
    if (!payload) { root.style.display = 'none'; return; }
    // A team match asks for the side too; the ships offered are that side's.
    var sides = document.getElementById('ns-sides');
    sides.textContent = '';
    sides.style.display = payload.sides.length ? 'flex' : 'none';
    payload.sides.forEach(function (label, n) {
        var button = document.createElement('button');
        button.type = 'button';
        button.className = 'net-ship' + (n === payload.side ? ' net-ship--on' : '');
        button.textContent = label;
        button.onclick = function () {
            dauntlessEvent('next-ship/side:' + n);
        };
        sides.appendChild(button);
    });
    document.getElementById('ns-title').textContent =
        payload.entering ? 'Choose your side and ship' : 'Your ship was lost';
    document.getElementById('ns-note').textContent =
        payload.entering ? 'Click a ship to enter the match.'
            : 'Choose a ship for your next life. Esc takes the same one again.';
    netShipButtons(document.getElementById('ns-ships'), 'next-ship',
                   payload.ships, payload.lost);
    root.style.display = 'flex';
}
