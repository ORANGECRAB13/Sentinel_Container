# Sentinel Web Frontend

Browser-based call simulator for testing the Sentinel AI Agent without needing a phone.

## Quick Start

### Option 1: Using Python (Recommended)

```bash
cd web
python -m http.server 8000
```

Then open `http://localhost:8000` in your browser.

### Option 2: Using Node.js

```bash
cd web
npx http-server -p 8000
```

### Option 3: Direct File Open

Simply open `index.html` directly in your browser (limited functionality due to CORS).

## How to Use

1. **Start the Voice Gateway**:
   ```bash
   docker compose up voice-gateway agent llm redis
   ```

2. **Open the Frontend**:
   - Navigate to `http://localhost:8000` in your browser

3. **Enter the Gateway URL** (default is pre-filled):
   ```
   ws://localhost:8080/ws/call
   ```

4. **Click "Start Call"**:
   - Simulates a Twilio call initiating
   - Generates random Call SID and Stream SID
   - Connects to the voice gateway

5. **Type Your Message**:
   - Enter what you'd like to say to the agent
   - Click "Send" or press Enter
   - The agent response streams in real-time

6. **Click "End Call"**:
   - Sends the Twilio "stop" event
   - Closes the connection

## Architecture

The frontend simulates the **Twilio Media Stream WebSocket protocol**:

1. **Connected Event** — Twilio notifies of connection start
2. **Start Event** — Twilio sends call metadata (SID, account, etc.)
3. **Media Events** — (Simulated) Audio frames from Twilio
4. **HTTP /infer** — Text is sent to agent as transcript
5. **SSE Stream** — Agent response streams back in real-time
6. **Stop Event** — Twilio notifies of call end

## Features

✅ **Real-time streaming** — Agent responses appear word-by-word
✅ **Message history** — Full conversation transcript visible
✅ **Status indicator** — Shows connection state
✅ **Action display** — Shows when agent triggers transfers
✅ **Mobile friendly** — Responsive design for tablets/phones
✅ **CORS safe** — Works with both local and remote gateways

## Troubleshooting

### "Connection Error"

- Verify voice-gateway is running: `docker compose logs voice-gateway`
- Check the gateway URL matches your setup (default: `ws://localhost:8080/ws/call`)
- If running Docker in a VM, use the VM's IP instead of `localhost`

### "Agent Error 422"

- The agent received malformed request data
- Check browser console for details
- Verify `.env` has `AGENT_URL=http://agent:8081` or similar

### "Empty Stream"

- Agent service may be down
- Check `docker compose logs agent`
- Verify LLM service is healthy: `docker compose logs llm`

## Example Conversation

```
You: What are the library hours?
Sentinel: The UNSW Main Library is open Mon-Fri 8am-10pm,
         Sat-Sun 10am-6pm during term. Hours may vary during
         exam periods and breaks. Check library.unsw.edu.au for updates.

You: Can I speak to someone about enrolment?
Sentinel: I can help with enrolment questions. What do you need?
          [If beyond scope] Let me transfer you to our Enrolment team.
          [Shows: 📤 Action: transfer → Student Services]
```
