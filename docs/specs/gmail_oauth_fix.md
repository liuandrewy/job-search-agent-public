# Fix Gmail OAuth Connection Error

**Status:** Backlog
**Priority:** P1
**Created:** 2026-02-06

## Problem

Clicking "Connect Gmail" on the pipeline page results in an "Access blocked / Authorization error / OAuth client not found" error from Google. The Gmail sync feature is fully built but unusable due to this OAuth configuration issue.

## Root Cause Analysis

The code in `dashboard/src/lib/gmail-auth.ts` is correct. The problem is **Google Cloud Console configuration** — there are up to 3 stacked issues:

### Issue 1: OAuth Consent Screen in "Testing" Mode (most likely)

Google Cloud projects start with the OAuth consent screen in **"Testing"** publishing status. In this mode, Google blocks all users except those explicitly added as test users. The error shown is "Access blocked: This app's request is invalid."

**Fix:** Either:
- Add your Google account as a test user in Google Cloud Console → APIs & Services → OAuth consent screen → Test users
- OR publish the app to "In production" (triggers a review for sensitive scopes, but `gmail.readonly` should pass easily)

### Issue 2: Redirect URI Not Authorized

The OAuth client in Google Cloud Console must have an **authorized redirect URI** that exactly matches what the code sends. The code builds the redirect URI as:

```
{NEXTAUTH_URL}/api/gmail/callback
```

Currently `NEXTAUTH_URL=http://localhost:3000`, so the redirect URI is `http://localhost:3000/api/gmail/callback`. This must be registered in Google Cloud Console → APIs & Services → Credentials → OAuth 2.0 Client → Authorized redirect URIs.

**Fix:** Add `http://localhost:3000/api/gmail/callback` as an authorized redirect URI for client ID `501524039870-...`.

### Issue 3: NEXTAUTH_URL Hardcoded to localhost

In `.env.local`, `NEXTAUTH_URL=http://localhost:3000`. This works for local dev, but on Vercel the redirect URI will still point to localhost, causing a mismatch with Google.

**Fix:**
- Set `NEXTAUTH_URL` in Vercel environment variables to the production URL (e.g. `https://your-dashboard.vercel.app`)
- Add the production callback URI to Google Cloud Console authorized redirect URIs: `https://your-dashboard.vercel.app/api/gmail/callback`

## Fix Plan

### Step 1: Google Cloud Console — Consent Screen
1. Go to [Google Cloud Console](https://console.cloud.google.com/) → APIs & Services → OAuth consent screen
2. Check the publishing status:
   - If "Testing": Add your email as a test user, OR switch to "In production"
3. Verify the Gmail API is enabled: APIs & Services → Enabled APIs → search for "Gmail API"

### Step 2: Google Cloud Console — Redirect URIs
1. Go to APIs & Services → Credentials
2. Click the OAuth 2.0 Client ID (`501524039870-...`)
3. Under "Authorized redirect URIs", ensure these are present:
   - `http://localhost:3000/api/gmail/callback` (local dev)
   - `https://<your-vercel-domain>/api/gmail/callback` (production)
4. Under "Authorized JavaScript origins", ensure these are present:
   - `http://localhost:3000`
   - `https://<your-vercel-domain>`

### Step 3: Vercel Environment Variables
1. Go to Vercel dashboard → project settings → Environment Variables
2. Add or update `NEXTAUTH_URL` = `https://<your-vercel-domain>`
3. Redeploy

### Step 4: Test Locally
1. Run `cd dashboard && npm run dev`
2. Go to `/pipeline` and click "Connect Gmail"
3. Should see Google consent screen (not "Access blocked")
4. Authorize, verify redirect back to `/pipeline?gmail=connected`
5. Click "Sync Now" and verify messages are fetched

### Step 5: Test on Vercel
1. Push and deploy
2. Repeat step 4 on the production URL

## Files Involved (no code changes needed)

| File | Role |
|------|------|
| `dashboard/src/lib/gmail-auth.ts` | OAuth2 client, auth URL generation, token exchange — **code is correct** |
| `dashboard/src/app/api/gmail/authorize/route.ts` | Initiates OAuth flow |
| `dashboard/src/app/api/gmail/callback/route.ts` | Handles Google redirect, stores tokens |
| `dashboard/src/app/api/gmail/sync/route.ts` | Manual sync endpoint |
| `dashboard/src/app/api/gmail/status/route.ts` | Connection status check |
| `dashboard/src/app/api/gmail/disconnect/route.ts` | Token revocation |
| `dashboard/.env.local` | Credentials and NEXTAUTH_URL |

## Notes

- Scope requested is `gmail.readonly` — this is a "restricted" scope in Google's terms, but verification is straightforward for personal-use apps
- The OAuth client secret in `.env.local` is a real credential — keep it out of version control (it's already in `.gitignore` via `.env.local`)
- No code changes are required to fix this — it's purely a Google Cloud Console + Vercel env config issue
