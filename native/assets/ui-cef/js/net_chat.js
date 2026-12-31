// net_chat.js -- chat in a match on a server (engine/net/features/chat.py).
// setNetChat({lines:[{kind,text}], input:{label,max}|null} | null)
(function () {
    function el(id) { return document.getElementById(id); }

    window.setNetChat = function (state) {
        var root = el('net-chat');
        if (!root) return;
        root.hidden = !state;
        var field = el('net-chat-input');
        var row = el('net-chat-entry');
        if (!state || !state.input) row.hidden = true;
        if (!state) return;

        var log = el('net-chat-log');
        log.textContent = '';
        state.lines.forEach(function (line) {
            var div = document.createElement('div');
            div.className = 'net-chat__line net-chat__line--' + line.kind;
            div.textContent = line.text;
            log.appendChild(div);
        });

        if (state.input && row.hidden) {
            row.hidden = false;
            el('net-chat-label').textContent = state.input.label;
            field.maxLength = state.input.max;
            field.value = '';
            field.focus();
            // Said outright: a page nobody has clicked fires no focus event.
            dauntlessEvent('kbd/focus:net-chat');
        }
    };

    // On the window, so it reads the line before text_capture.js blurs it.
    window.addEventListener('keydown', function (e) {
        if (!e.target || e.target.id !== 'net-chat-input') return;
        if (e.key === 'Enter') {
            dauntlessEvent('net-chat/send:' + encodeURIComponent(e.target.value));
        } else if (e.key === 'Escape') {
            dauntlessEvent('net-chat/close');
        }
    }, true);
})();
