# ReclaimAI frontend API contract

The browser uses JSON over HTTPS at the configured API base. Paths below are relative to `/api`. The canonical field definitions are in [models.ts](src/api/models.ts). A backend implementing these shapes can use the existing pages directly.

## Transport, sessions and errors

- Use UTF-8 JSON with `Content-Type: application/json`. A successful mutation can return 204 only where the client ignores its body. Collections use `Page<T> = { items: T[], total: number, page: number, pageSize: number }`. Page numbers start at 1. Return an empty collection with total 0 when nothing matches.
- Use opaque, path-safe string IDs, ISO 8601 timestamps with an offset, local calendar dates as `YYYY-MM-DD`, and optional local times as `HH:mm`. Interpret local report dates and times in the venue's timezone. Image URLs can be same-origin paths or authorized HTTPS URLs. Represent missing images with null.
- **Public** permits signed-out access. **Member** requires a valid session and object-level authorization for the resource. **Admin** adds server-side role and operation checks. Treat every identifier, requested filter and client-supplied value as untrusted.
- All fetches include cookies. Set a Secure, HttpOnly session cookie with an appropriate SameSite policy. Protect state-changing methods by checking Origin, requiring `X-Reclaim-Request: 1`, and rejecting unauthorized cross-origin requests. Configure credentialed CORS only for explicitly trusted frontend origins if using a separate API origin. Multipart requests let the browser set the boundary.
- Serve sensitive responses with `Cache-Control: no-store`. Keep private evidence, answer keys, internal prompts and unredacted agent logs off public and member report projections. Never return expected verification answers. Renderable fields must be safe, user-facing strings.
- Error example: `{"error":{"code":"validation_failed","message":"Choose a supported image format."}}`. Return appropriate HTTP statuses including 400/422 for invalid input, 401 for expired or absent sessions, 403 for denied access, 404 for unavailable records, 409 for stale/duplicate transitions, 413 for oversized payloads, 429 for rate limits, and 5xx for service failures. A 2xx HTML page at an API path is an integration error. Requests can be cancelled by navigation. A cancelled client request can still have reached the server.
- Pagination, filtering, deduplication and authorization apply before generating the response. Sort lists deterministically, typically newest first. Empty query parameters mean no filter. For paginated queries return the requested page and a positive pageSize.

## Authentication and overview

| Method and path       | Access | Input                                                        | Success response                                                                                                                            |
| --------------------- | ------ | ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------- |
| GET `/health`         | Public | None                                                         | Service health, configured storage/media backend, and UTC timestamp (503 when database check fails).                                        |
| GET `/auth/login`     | Public | Browser navigation with `returnTo`, a local application path | Renders or redirects to the configured identity provider (Firebase Auth or local sign-in), issues HttpOnly cookie, redirects to `returnTo`. |
| POST `/auth/local`    | Public | JSON `{email, password, returnTo}` + `X-Reclaim-Request: 1`  | `User` and `HttpOnly` session cookie (local/test auth mode only).                                                                           |
| POST `/auth/firebase` | Public | JSON `{idToken, returnTo}` + `X-Reclaim-Request: 1`          | Verifies Firebase ID token server-side, issues `HttpOnly` session cookie, returns `{user, redirectTo}`.                                     |
| POST `/auth/register` | Public | Form `name`, `email`, `password` + `X-Reclaim-Request: 1`    | 201 with `User` (`user` role enforced server-side) in local mode.                                                                           |
| GET `/auth/me`        | Member | None                                                         | `User` with id, name, email and role, either user or admin.                                                                                 |
| POST `/auth/logout`   | Member | No body                                                      | 204 after invalidating the server session.                                                                                                  |
| GET `/dashboard`      | Member | None                                                         | `Dashboard` with statistics, recent activity, match notifications and the member's report timelines.                                        |
| GET `/settings`       | Member | None                                                         | `Settings` with boolean matchAlerts and recoveryAlerts.                                                                                     |
| PATCH `/settings`     | Member | Both preference booleans as JSON                             | Saved `Settings`.                                                                                                                           |

The identity provider callback and authorization state/nonce checks belong to the backend. Restrict return destinations to trusted local paths, including rejection of protocol-relative, backslash and encoded redirect tricks. The development adapter's `POST /auth/demo` endpoint exists only in memory.

## Reporting and image analysis

| Method and path           | Access           | Input                                                                                                                          | Success response                                                                                                      |
| ------------------------- | ---------------- | ------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------- |
| GET `/reports`            | Public or Member | `scope=public\|mine`, `kind=lost\|found`, category, q, page. Search item name and location. The mine scope requires a session. | `Page<PublicReport>`                                                                                                  |
| GET `/reports/:id`        | Member           | Report ID                                                                                                                      | Authorized public report projection with timeline. This also supports reports referenced by authorized notifications. |
| POST `/reports/lost`      | Member           | Multipart report fields below and `Idempotency-Key`                                                                            | 201 with persisted `LostReport`, including ID and actual status.                                                      |
| POST `/reports/found`     | Member           | Same multipart shape                                                                                                           | 201 with persisted `FoundReport`.                                                                                     |
| POST `/images/analyze`    | Member           | Multipart field image                                                                                                          | 200 or 202 with `ImageAnalysis` including job ID and status.                                                          |
| GET `/images/analyze/:id` | Member           | User-owned analysis job ID                                                                                                     | Latest `ImageAnalysis`. The user can check a pending job again.                                                       |

Report fields are name, category, brand, colour, description, campus, building, location, date, time, features and marks. Name, category, description, campus and date are required. Files use optional `image` for a public item photo and `proof` for private ownership proof. The latter, features and marks must be stored separately from the public projection. Max input lengths are 140 characters for short text and 2,000 for descriptions and evidence. Supported categories are Accessories, Bags, Clothing, Documents, Electronics, Keys and Other. Validate all inputs again on the server.

Both file controls accept JPEG, PNG and WebP up to 5 MiB each. Validate content signatures, decode safely, restrict image dimensions, strip sensitive metadata, and authorize access to uploaded proof. A content-type supplied by the browser is insufficient. Scope each idempotency key to the member and endpoint. Replays of an identical request return its original result. Reject reuse with a changed payload.

Analysis states are queued, processing, completed and failed. Completed suggestions can contain name, category, colour, brand and description. Description carries visual characteristics. An optional message explains the result or failure. The user explicitly applies and edits suggestions before a report is submitted.

## Matching, claims and verification

| Method and path           | Access | Input                                                            | Success response                                                                                       |
| ------------------------- | ------ | ---------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| GET `/matches`            | Member | strength, category, date, status, page                           | `Page<Match>` scoped to the user.                                                                      |
| GET `/matches/:id`        | Member | Match ID                                                         | `Match` with both sanitized report projections.                                                        |
| POST `/claims`            | Member | JSON `{"matchId":"…"}`                                           | New or existing authorized `OwnershipClaim` for this member and match. Enforce uniqueness server-side. |
| GET `/claims`             | Member | page                                                             | `Page<OwnershipClaim>`                                                                                 |
| GET `/claims/:id`         | Member | Claim ID                                                         | `OwnershipClaim`, including generated prompts for pending claims.                                      |
| POST `/claims/:id/submit` | Member | Multipart fields `answer.<questionId>` and optional file `proof` | Updated `OwnershipClaim` after persisting the submission. Replays must be safe.                        |

`Match.score` and metrics.image, description, location and timestamp are finite numbers from 0 through 100. The backend supplies strength (strong, potential or weak), status (open, under_review or closed), explanations and missing evidence. These are similarity scores. The API makes no ownership determination from the displayed number alone.

`OwnershipClaim.status` is pending, submitted, under_review, approved or rejected. The backend generates `VerificationQuestion {id,prompt}`, associates it with the claim, validates that the submitted question IDs match the active set, and processes the answers privately. User answers are form inputs in memory until navigation or successful submission. The client never evaluates answers. The review service authorizes and records decisions.

## Notifications, recovery and agent events

| Method and path                   | Access        | Input                             | Success response                                                                                                                                                |
| --------------------------------- | ------------- | --------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| GET `/notifications`              | Member        | page and optional read=true/false | `Page<Notification>` ordered by at. Kinds are match, verification and recovery.                                                                                 |
| GET `/notifications/unread-count` | Member        | None                              | `{"unread":3}` with an actual count.                                                                                                                            |
| POST `/notifications/:id/read`    | Member        | JSON `{"read":true}` or false     | Updated notification or 204. Set the requested value idempotently.                                                                                              |
| GET `/recoveries`                 | Member        | page                              | `Page<Recovery>` with collectionStatus, events and optional handover.                                                                                           |
| POST `/recoveries/:id/redeem`     | Admin/Finder  | JSON `{code, expectedUpdatedAt?}` | Validates and atomically redeems a single-use handover code, returning updated `Recovery` (`Item returned`).                                                    |
| GET `/media/reports/:id`          | Public/Member | Report photo ID                   | Serves sanitized item photo (`X-Content-Type-Options: nosniff`). Archived report photos require owner/admin session.                                            |
| GET `/media/proofs/:kind/:id`     | Owner/Admin   | Entity kind (`report\|claim`), ID | Serves private ownership proof strictly to the uploader or an administrator (`Cache-Control: no-store`).                                                        |
| GET `/agents/summary`             | Member        | Optional workflowId               | `{workflowIds:string[],agents:{name,status,task,successful,failed}[],progress:number\|null}`. Names match agentNames. Progress is a percentage when meaningful. |
| GET `/agents/executions`          | Member        | agent, workflowId, page           | `Page<AgentExecution>` in reverse chronological order.                                                                                                          |

Use the six exact labels from `recoverySteps` for recovery event labels. Include completed events with their actual timestamps. The view marks remaining steps as awaiting an event. Omit `handover` entirely unless this participant may receive active collection instructions and code. The optional object contains instructions, code and expiresAt. Generate, expire, revoke, rate-limit and redeem codes on the backend. Recheck access before each response and validate the code at actual collection.

Execution rows provide the current task description, retry status, status, startedAt, durationMs and progress. Use null duration until a measured duration exists. Agent summaries aggregate real operations and include zero counts or an empty list where appropriate. The UI requests fresh state on filter changes and manual refresh. No display timer advances an investigation.

## Administrator operations

`:section` is one of reports, matches, claims, suspicious, recoveries, disputes and executions. The frontend uses separate administrator navigation, data queries and confirmation dialogs.

| Method and path                    | Access | Input                                                                     | Success response                                                                                                                |
| ---------------------------------- | ------ | ------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| GET `/admin/statistics`            | Admin  | None                                                                      | `AdminStatistics` with reports, openClaims, awaitingRecovery, disputes and byCategory.                                          |
| GET `/admin/:section`              | Admin  | q, status, page and optional kind for reports                             | `Page<AdminRecord> & {statuses:string[]}`. Return all applicable status filter options, including when results are empty.       |
| GET `/admin/:section/:id`          | Admin  | Section and record ID                                                     | `AdminDetail` with a review summary, labeled details, timestamped history and available actions.                                |
| POST `/admin/:section/:id/actions` | Admin  | JSON `{action:string,expectedUpdatedAt:string,code?:string,note?:string}` | 200 with outcome or 204 after the transition commits. `code` is required for `redeem_handover`. Return 409 if stale or invalid. |

The server chooses each row's available actions, each with id and label. For example a report might allow archiving, a claim might allow approval or rejection, and an execution log might be read-only. Populate review details appropriate to the section, such as claim review evidence, a dispute summary, or execution duration and retry history. Never return expected verification answers. Authorize access to every detail, recheck transitions on mutation, audit sensitive actions and reject stale writes atomically.
