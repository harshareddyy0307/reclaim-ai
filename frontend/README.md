# ReclaimAI

**The Lost & Found Detective**  
Lost Something? Let AI Find It.

A React, strict TypeScript and Vite frontend for lost-item reporting, evidence comparison, ownership verification and coordinated handover. The public landing page includes a labeled, interactive wallet comparison. The production application uses the configured API for operational data.

## Run locally

Use Node.js 22.12+ or Node.js 24 and npm. From the project root:

```sh
cd frontend
npm ci
npm run dev:demo
```

Open the address printed by Vite. Demo mode starts with a fictional member session. Use **Get Started** to explore, or **Sign In → Demo administrator** to inspect administration. Sample records live in memory and reset on reload. Uploaded private evidence and answers are excluded from fixture responses. The sample image extractor returns a clearly identified wallet fixture.

For real API integration, run `npm run dev`. The default base is `/api`. Use a reverse proxy that serves the frontend and API on one origin, or set `VITE_API_BASE` in a local `.env.local` to your backend origin plus API prefix. Restart Vite after changing environment values. Only the public landing illustration is self-contained when the backend is offline.

## Commands

| Command                | Purpose                                                                    |
| ---------------------- | -------------------------------------------------------------------------- |
| `npm run dev`          | Development server using the real API                                      |
| `npm run dev:demo`     | Local development with labeled fictional records                           |
| `npm run build`        | Strict type check and optimized production build in dist                   |
| `npm run preview`      | Serve the built frontend locally                                           |
| `npm test`             | Vitest component, accessibility, transport and privacy tests               |
| `npm run test:browser` | Chromium workflow, responsive layout and axe checks against a running demo |
| `npm run lint`         | ESLint and React Hooks checks                                              |
| `npm run format:check` | Check Prettier formatting                                                  |
| `npm run format`       | Apply Prettier                                                             |

Browser tests default to `http://127.0.0.1:5173`. Run `npm run build` first for the production boundary checks. Start `npm run dev:demo -- --host 127.0.0.1 --port 5173 --strictPort` in another terminal. The runner searches standard Chrome, Chromium and Edge installation paths. Set `BROWSER_PATH` for another executable and `TEST_BASE_URL` to test another local demo port. It uses an isolated headless session and writes review screenshots to the operating system's temporary directory.

## UI and accessibility

Public routes support browsing, responsive navigation, dark/light themes and reduced-motion preferences. Members can create lost and found reports, inspect heuristic match scores, submit a private claim, read alerts, follow handover milestones and inspect agent executions. Administrators use separate review queues, per-record details, paginated tables and confirmed backend actions.

The component library provides semantic inputs, native modal dialogs, keyboard focus styles, live request feedback, upload validation, privacy notices and accessible alternatives to graphs. Automated checks cover selected WCAG A/AA rules. Manual assistive-technology testing with the integrated backend remains part of release verification.

## Integration and submission

Use [API_CONTRACT.md](API_CONTRACT.md) for transport and payload details and [FRONTEND_HANDOFF.md](FRONTEND_HANDOFF.md) for Google Antigravity integration. The artifact is local frontend source. The final submission owner will create the public single-branch GitHub repository and submit its clone URL ending in `.git` after backend integration. Retain the root ignore rules for dependencies, build output, credentials and caches.
