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
const micBtnRef    = document.getElementById('mic-btn');
const wsUrlInput   = document.getElementById('ws-url');

// ── State ─────────────────────────────────────────────────────────────────────
let ws            = null;
let callSid       = null;
let timerInterval = null;
let callSeconds   = 0;
let currentAgentMsgEl = null;
let agentBuffer   = '';
let ttsEnabled    = true;
let recognition   = null;
let micActive     = false;

let sentenceBuffer = '';
const audioQueue   = [];
let audioPlaying   = false;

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
    if (micBtnRef) micBtnRef.disabled = !active;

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
                sentenceBuffer = '';
                audioQueue.length = 0;
                audioPlaying = false;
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
                if (ttsEnabled) {
                    sentenceBuffer += msg.text;
                    const { sentences, remainder } = extractSentences(sentenceBuffer);
                    sentenceBuffer = remainder;
                    sentences.forEach(s => enqueueAudio(s));
                }
                break;

            case 'done':
                setDot('connected');
                showTyping(false);
                if (ttsEnabled && sentenceBuffer.trim()) {
                    enqueueAudio(sentenceBuffer.trim());
                }
                sentenceBuffer = '';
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
    sentenceBuffer = '';
    audioQueue.length = 0;
    audioPlaying = false;

    if (reason) appendMsg('system', reason);

    if (currentAudio) { currentAudio.pause(); currentAudio = null; }
    window.speechSynthesis && window.speechSynthesis.cancel();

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

// ── Sentence streaming helpers ────────────────────────────────────────────────
function extractSentences(buffer) {
    const re = /[.!?](?:\s|$)/g;
    const sentences = [];
    let lastEnd = 0, match;
    while ((match = re.exec(buffer)) !== null) {
        const sentence = buffer.slice(lastEnd, match.index + 1).trim();
        if (sentence) sentences.push(sentence);
        lastEnd = match.index + match[0].length;
    }
    return { sentences, remainder: buffer.slice(lastEnd).trim() };
}

function enqueueAudio(text) {
    if (!text.trim()) return;
    audioQueue.push(text);
    if (!audioPlaying) drainQueue();
}

async function drainQueue() {
    if (!audioQueue.length) { audioPlaying = false; return; }
    audioPlaying = true;
    const text = audioQueue.shift();
    try {
        const url = `${ttsBaseUrl()}/tts?text=${encodeURIComponent(text)}`;
        currentAudio = new Audio(url);
        currentAudio.onended = () => drainQueue();
        currentAudio.onerror = () => { _browserSpeak(text); drainQueue(); };
        await currentAudio.play();
    } catch {
        _browserSpeak(text);
        drainQueue();
    }
}

// ── TTS ───────────────────────────────────────────────────────────────────────
const ttsBaseUrl = () => {
    const wsUrl = document.getElementById('ws-url').value.trim();
    // Derive voice-gateway URL from agent WS URL
    // ws://localhost:8081/ws/chat → http://localhost:8080
    return 'http://localhost:8080';
};

let currentAudio = null;

function _browserSpeak(text) {
    if (!window.speechSynthesis) return;
    window.speechSynthesis.cancel();
    const utt = new SpeechSynthesisUtterance(text);
    utt.rate = 1.05;
    window.speechSynthesis.speak(utt);
}

// ── Microphone ────────────────────────────────────────────────────────────────
const micBtn = document.getElementById('mic-btn');

function toggleMic() {
    if (!('webkitSpeechRecognition' in window) && !('SpeechRecognition' in window)) {
        appendMsg('system', 'Speech recognition not supported in this browser.');
        return;
    }
    if (micActive) {
        recognition && recognition.stop();
        return;
    }
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    recognition = new SR();
    recognition.lang = 'en-AU';
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;

    recognition.onstart = () => {
        micActive = true;
        micBtn.querySelector('.icon').textContent = '🔴';
        setStatus('Listening…');
    };

    recognition.onresult = (e) => {
        const transcript = e.results[0][0].transcript;
        msgInput.value = transcript;
        sendMessage();
    };

    recognition.onend = () => {
        micActive = false;
        micBtn.querySelector('.icon').textContent = '🎤';
        if (callSid) setStatus('Connected');
    };

    recognition.onerror = (e) => {
        micActive = false;
        micBtn.querySelector('.icon').textContent = '🎤';
        appendMsg('system', 'Mic error: ' + e.error);
    };

    recognition.start();
}

if (micBtn) micBtn.addEventListener('click', toggleMic);

// ── Settings toggle ───────────────────────────────────────────────────────────
function toggleSettings() {
    const panel = document.getElementById('settings-panel');
    panel.classList.toggle('open');
}

function toggleTTS() {
    ttsEnabled = !ttsEnabled;
    const btn = document.getElementById('tts-toggle');
    if (btn) btn.textContent = ttsEnabled ? '🔊 Voice on' : '🔇 Voice off';
    if (!ttsEnabled) window.speechSynthesis && window.speechSynthesis.cancel();
}
