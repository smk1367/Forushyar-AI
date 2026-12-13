# Forushyar AI - Development Checkpoint

Date: 2026-12-13

## Current version

- Active source: V4.2
- Experimental source: V5.3
- Extension: 300
- AudioSocket: 9073
- STT: Speechmatics Realtime Persian
- LLM: Groq Qwen3.8-27B
- TTS: Edge Persian Dilara
- Dashboard and call analytics operational

## Infrastructure diagnostics

- Legacy Docker voice conflicts with managed voice.
- Legacy voice container must remain stopped.
- DNS resolver rejected DNS requests.
- Cloudflare and Google DNS tested successfully.
- Runtime DNS workaround applied.
- Permanent DNS configuration pending.
- STT, LLM and TTS recovered after DNS correction.

## Confirmed software problems

1. Local intent routing confuses product catalog
   questions with real-time inventory questions.

2. Persian number normalization fails on separated
   hundreds, such as "هشت صد و بیست".

3. Audio queue clearing may discard early speech.

4. Current architecture is not true full-duplex.

5. Local conditional routing can bypass Qwen
   before customer intent is properly understood.

## V4.3 candidate

An in-memory candidate was tested for catalog
intent and separated Persian hundreds.

Text regression tests: 12/12 PASS.

Candidate not installed in production.
This does not establish live telephone quality.

## Next development direction

- Qwen as primary conversation decision engine.
- Function calling for authoritative product prices.
- Deterministic price and quantity calculations.
- No invented prices or inventory.
- Better conversational context.
- Natural Iranian Persian conversation.
- Improve full-duplex and interruption handling.
- Validate with real telephone conversations.

## Deployment constraints

- Keep dashboard and knowledge management.
- Preserve CRM, Grandstream and extension 300.
- Preserve call history and analytics.
- Back up before modifications.
- Test outside production first.
- Obtain approval before deployment.
- Never publish API keys or customer records.

## Status

Development paused.
No V4.3 production patch applied.
