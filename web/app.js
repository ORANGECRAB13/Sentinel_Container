'use strict';

// ── DOM refs ──────────────────────────────────────────────────────────────────
const connDot      = document.getElementById('conn-dot');
const avatar       = document.getElementById('avatar');
const callStatus   = document.getElementById('call-status');
const callTimer    = document.getElementById('call-timer');
const messagesDiv  = document.getElementById('messages');
const typingEl     = document.getElementById('typing');
const msgInput     = document.getElementById('msg-input');
const sendBtn      = document.getElementById('send-btn');
const callBtn      = document.getElementById('call-btn');
const endBtn       = document.getElementById('end-btn');
const wsUrlInput   = document.getElementById('ws-url');

// ── State ─────────────────────────────────────────────────────────────────────
let ws            = null;
let callSid       = null;
let timerInterval = null;
let callSeconds   = 0;
let currentAgentMsgEl = null;
let agentBuffer   = '';

// ── Helpers ───────────────────────────────────────────────────────────────────
function setStatus(text) { callStatus.textContent = text; }

function setDot(state) {
    connDot.className = 'connection-dot ' + (state || '');
}

function startTimer() {
    callSeconds = 0;
    callTimer.textContent = '0:00';
    timerInterval = setInterval(() => {
        callSeconds++;
        const m = Math.floor(callSeconds / 60);
        const s = String(callSeconds % 60).padStart(2, '0');
        callTimer.textContent = `${m}:${s}`;
    }, 1000);
}

function stopTimer() {
    clearInterval(timerInterval);
    callTimer.textContent = '';
}

function scrollMessages() {
    messagesDiv.scrollTop = messagesDiv.scrollHeight;
}

function appendMsg(type, text) {
    // Keep typing indicator at bottom
    typingEl.remove();
    const el = document.createElement('div');
    el.className = 'msg ' + type;
    el.textContent = text;
    messagesDiv.appendChild(el);
    messagesDiv.appendChild(typingEl);
    scrollMessages();
    return el;
}

function showTyping(visible) {
    typingEl.className = 'typing-indicator' + (visible ? ' visible' : '');
    scrollMessages();
}

function setCallActive(active) {
    callBtn.disabled = active;
    endBtn.disabled  = !active;
    msgInput.disabled  = !active;
    sendBtn.disabled   = !active;

    if (active) {
        avatar.classList.add('active');
        setDot('connected');
    } else {
        avatar.classList.remove('active');
        setDot('');
    }
}

// ── WebSocket ─────────────────────────────────────────────────────────────────
function startCall() {
    const url = wsUrlInput.value.trim();
    if (!url) { setStatus('Enter a WebSocket URL'); return; }

    setStatus('Connecting…');
    setDot('calling');
    callBtn.disabled = true;

    try {
        ws = new WebSocket(url);
    } catch (e) {
        setStatus('Invalid URL');
        callBtn.disabled = false;
        setDot('');
        return;
    }

    ws.onopen = () => {
        // Send "start" to initiate the call session
        ws.send(JSON.stringify({ type: 'start' }));
        setStatus('Connecting…');
    };

    ws.onmessage = (event) => {
        let msg;
        try { msg = JSON.parse(event.data); } catch { return; }

        switch (msg.type) {

            case 'call_started':
                callSid = msg.call_sid;
                setCallActive(true);
                setStatus('Connected');
                startTimer();
                appendMsg('system', `Call started — ${callSid}`);
                msgInput.focus();
                break;

            case 'delta':
                setDot('thinking');
                showTyping(false);
                if (!currentAgentMsgEl) {
                    agentBuffer = '';
                    currentAgentMsgEl = appendMsg('agent', '');
                }
                agentBuffer += msg.text;
                currentAgentMsgEl.textContent = agentBuffer;
                scrollMessages();
                break;

            case 'done':
                setDot('connected');
                showTyping(false);
                currentAgentMsgEl = null;
                agentBuffer = '';
                if (msg.action) {
                    appendMsg('action', `↗ ${msg.action.type.toUpperCase()} → ${msg.action.department || ''}`);
                }
                msgInput.focus();
                break;

            case 'error':
                appendMsg('system', '⚠ ' + msg.message);
                setDot('connected');
                showTyping(false);
                currentAgentMsgEl = null;
                agentBuffer = '';
                break;

            case 'call_ended':
                handleCallEnded('Call ended by server');
                break;
        }
    };

    ws.onerror = () => {
        setStatus('Connection error');
        handleCallEnded('Connection error');
    };

    ws.onclose = () => {
        if (callSid) {
            handleCallEnded('Disconnected');
        } else {
            setStatus('Could not connect');
            callBtn.disabled = false;
            setDot('');
        }
    };
}

function endCall() {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
        handleCallEnded('');
        return;
    }
    ws.send(JSON.stringify({ type: 'stop' }));
    // handleCallEnded will be called when we receive 'call_ended' or onclose fires
}

function handleCallEnded(reason) {
    stopTimer();
    setCallActive(false);
    setStatus(reason || 'Call ended');
    callBtn.disabled = false;
    showTyping(false);
    currentAgentMsgEl = null;
    agentBuffer = '';

    if (reason) appendMsg('system', reason);

    if (ws) {
        ws.onclose = null; // prevent double-firing
        ws.close();
        ws = null;
    }
    callSid = null;
}

function sendMessage() {
    const text = msgInput.value.trim();
    if (!text || !ws || ws.readyState !== WebSocket.OPEN) return;

    appendMsg('user', text);
    ws.send(JSON.stringify({ type: 'transcript', text }));
    msgInput.value = '';

    // Show typing indicator while waiting
    showTyping(true);
    setDot('thinking');
}

// ── Event listeners ───────────────────────────────────────────────────────────
callBtn.addEventListener('click', startCall);
endBtn.addEventListener('click', endCall);
sendBtn.addEventListener('click', sendMessage);
msgInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendMessage();
    }
});

// ── Settings toggle ───────────────────────────────────────────────────────────
function toggleSettings() {
    const panel = document.getElementById('settings-panel');
    panel.classList.toggle('open');
}
