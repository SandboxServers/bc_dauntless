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
    netShipButtons(document.getElementById('ns-ships'), 'next-ship',
                   payload.ships, payload.lost);
    root.style.display = 'flex';
}
