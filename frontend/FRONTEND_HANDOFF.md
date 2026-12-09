# Frontend handoff to Google Antigravity

The frontend is ready for a backend implementing [the HTTP contract](API_CONTRACT.md). The browser submits reports, displays analysis results and correlates workflow updates through opaque IDs. Persistence, account sessions, autonomous agents, verification decisions, notifications and handover authorization belong to the service.

## Project layout

| Location                                                                    | Responsibility                                                                                  |
| --------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| `src/main.tsx`                                                              | Router, lazy route boundaries, theme bootstrap, skip navigation                                 |
| `src/pages/Landing.tsx`                                                     | Public landing page, illustrative wallet analysis, process, agent explorer and privacy sections |
| `src/pages/Workspace.tsx`                                                   | Session gate, responsive member and admin navigation                                            |
| `src/pages/ReportForm.tsx`                                                  | Shared five-step lost/found report, photo, private evidence, extraction, review and submission  |
| `src/pages/Browse.tsx`, `Dashboard.tsx`, `Matches.tsx`                      | Public reports, member overview, filtering and detailed comparisons                             |
| `src/pages/Claims.tsx`, `Notifications.tsx`, `Recoveries.tsx`, `Agents.tsx` | Claim review, notifications, collection timeline and execution history                          |
| `src/pages/Admin.tsx`, `Settings.tsx`, `SignIn.tsx`                         | Administrator review, saved notification preferences and server login entry                     |
| `src/api/models.ts`                                                         | Domain types, category values, agent names and recovery stages                                  |
| `src/api/client.ts`, `hooks.ts`                                             | Credentialed JSON/multipart transport, abortable queries, guarded mutations and errors          |
| `src/api/mock.ts`                                                           | Development-only synthetic fixtures and transient state                                         |
| `src/components/`                                                           | Brand, navigation, upload, dialog, pagination, progress and request-state components            |
| `src/styles.css`, `src/workspace.css`                                       | Theme tokens, layouts, reduced motion and responsive styles                                     |
| `public/media/`                                                             | Optimized WebP logo variants and two generated illustrative wallet photographs                  |
| `tests/`                                                                    | Vitest/Testing Library tests and browser-driven axe and workflow checks                         |

## Completed routes

- Public: `/`, `/#how`, `/#about`, `/browse`, `/signin`.
- Member overview and reports: `/app`, `/app/report/lost`, `/app/report/found`, `/app/browse`, `/app/reports`, `/app/reports/:id`.
- Matching and verification: `/app/matches`, `/app/matches/:id`, `/app/claims`, `/app/claims/:id`.
- Recovery operations: `/app/notifications`, `/app/recoveries`, `/app/agents`, `/app/settings`.
- Administration: `/admin`, `/admin/reports`, `/admin/matches`, `/admin/claims`, `/admin/suspicious`, `/admin/recoveries`, `/admin/disputes`, `/admin/executions`, `/admin/analytics`.

## Types and endpoints

The API contracts include User, LostReport, FoundReport, ImageAnalysis, Match, MatchExplanation, VerificationQuestion, OwnershipClaim, Notification, Recovery, AgentExecution and DashboardStatistics. Shared report projections contain only public details. Reviewers receive authorized summaries through AdminDetail. Dashboard, AdminStatistics, Settings and Page<T> describe composite responses. Use the exact TypeScript field names, enums and units.

Implement the auth routes (`/api/auth/login`, `/api/auth/me`, `/api/auth/logout`) first, then `/api/dashboard`, `/api/reports`, `/api/reports/lost` and `/api/reports/found`. Add `/api/images/analyze`, `/api/matches`, `/api/claims`, `/api/notifications`, `/api/recoveries`, `/api/agents/executions`, `/api/agents/summary`, `/api/settings` and `/api/admin/statistics`. Detail, mutation, unread-count and administration endpoints are enumerated in [API_CONTRACT.md](API_CONTRACT.md) with request and response definitions.

## Authentication and integration

1. Implement the identity-provider redirect, callback and cookie session lifecycle. Return 401 to API calls until authenticated. Keep the login destination local and validated. The frontend stores the theme preference in localStorage. It does not store account tokens or ownership answers there.
2. Enforce member ownership, role checks, anti-CSRF checks and rate limits in the service, including on multipart upload routes. Restrict all private claims, execution events, handover instructions and codes before serialization. Treat UI route guards as navigation conveniences.
3. Persist public reports and private evidence with separate access rules. Enforce idempotency, content validation, metadata stripping and upload limits. Return a committed report with the true status. Return extractable image attributes only after analysis completes.
4. Persist match explanations, missing evidence and source scores. Generate fresh private questions on the server. Store answers securely, evaluate evidence and record review decisions. The client only requests and renders transitions.
5. Deliver per-user notification counts, status histories, agent execution summaries and secure collection information. Populate only authorized active handover codes. Redemption and dispute resolution require transactional server checks.
6. Route `/api/*` to the service before the SPA fallback. Serve Vite's `dist/` as static files, and return `index.html` for frontend deep links including `/app/*` and `/admin/*`. Serve hashed assets with immutable caching, and avoid caching sensitive responses. Configure HTTPS and security headers at deployment.

## Configuration and verification

| Variable                        | Use                                                                                                                                         |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `VITE_API_BASE`                 | Defaults to same-origin `/api`. It is a build-time, public value. A separate API origin needs explicit credentialed CORS configuration.     |
| `VITE_USE_MOCKS`                | Defaults to false. Setting true in development or running Vite in demo mode enables marked fixtures. Production builds exclude the adapter. |
| `BROWSER_PATH`, `TEST_BASE_URL` | Optional browser-test environment values. See the README.                                                                                   |

From `frontend/`, run `npm ci`, `npm run lint`, `npm test`, `npm run format:check` and `npm run build`. Start `npm run dev:demo` and run `npm run test:browser` in another terminal. For integration, use `npm run dev` or serve the production build with the real API. The local build uses Rollup's WebAssembly distribution for compatibility with Windows application control.

Before competition submission, exercise two independent member sessions and an administrator against the deployed service. Verify cross-account denials, expired sessions, duplicate report submissions, actual analysis failures, claim revisions, expired handover codes and concurrent admin decisions. Run the end-to-end checks with real service fixtures. Keep dependencies and build outputs excluded from Git, then check the combined repository size, public visibility, single branch and submission clone URL.

## Local verification results

The production build and strict type checks passed locally. Ten Vitest tests cover the landing interactions, report retries, upload validation, privacy projections, claim submission and API error handling. The browser suite exercised the found-report submission flow, comparison and claim submission, read-state updates, admin review details and confirmed actions. It also verified the production sign-in boundary, member rejection from the admin area and visible API errors.

Chrome completed 16 axe audits of representative screens and interaction states. Desktop and 320px mobile screenshots were inspected, and layout checks also covered 375px, 768px, 1024px and 1920px widths. Selected measured text contrast ratios follow.

| Text and background                                    | Dark theme | Light theme |
| ------------------------------------------------------ | ---------- | ----------- |
| Primary text on the page                               | 18.55:1    | 16.59:1     |
| Secondary text on a card                               | 8.49:1     | 7.43:1      |
| Accent text on a raised surface                        | 7.44:1     | 6.13:1      |
| White primary-button text at the lighter gradient stop | 5.37:1     | 5.37:1      |
