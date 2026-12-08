# Google Drive intake

WattReady can monitor one operator-selected Drive folder within the workspace. New or updated PDFs in that folder enter the existing quarantine and preflight queue for the selected project. The browser can close after the connection is made. The importer reads direct children only and ignores shortcuts and non-PDFs.

## Deploy the Google OAuth client

1. In [Google Cloud Console](https://console.cloud.google.com/), enable the Google Drive API and configure the OAuth consent screen. For a test deployment, add the Google account you will use as a test user when applicable.
2. Create a **Web application** OAuth client. Register this exact redirect URI for the Render preview:

   ```text
   https://wattready-ai-preview.onrender.com/api/v1/drive/callback
   ```

   For local development register `http://localhost:5173/api/v1/drive/callback` if localhost is the origin you use for WattReady.
3. In the hosting dashboard, set the following runtime environment variables. Keep values out of Git and chat.

   | Variable | Value |
   | --- | --- |
   | `WATTREADY_GOOGLE_CLIENT_ID` | Google OAuth web client ID |
   | `WATTREADY_GOOGLE_CLIENT_SECRET` | Google OAuth web client secret |
   | `WATTREADY_GOOGLE_REDIRECT_URI` | Exact redirect URI registered above |
   | `WATTREADY_GOOGLE_TOKEN_ENCRYPTION_KEY` | A Fernet key generated once from a trusted shell |

   To generate the key in the application's environment:

   ```sh
   uv run --locked python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
   ```

   Preserve the key across restarts. Replacing it requires reconnecting Drive. `WATTREADY_AUTOMATIC_PREFLIGHT` must be enabled. The optional `WATTREADY_GOOGLE_DRIVE_POLL_SECONDS` defaults to 60 seconds.
4. Select the WattReady project, paste a Drive folder link or folder ID, and select **Connect Google Drive**. Complete Google consent in the new tab and return to WattReady. Use a dedicated folder with test PDFs for this preview.

WattReady asks Google for the Drive read-only scope so it can discover future files. The Google permission can cover all Drive files available to the signed-in account. WattReady limits its importer to the selected folder and checks membership before saving each PDF. Google may require consent-screen verification before wider rollout. External OAuth applications in Testing can issue refresh tokens that expire after seven days.

## HTTP routes

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/api/v1/drive` | Operator-only connection status |
| POST | `/api/v1/drive/connect` | Starts authorization for the selected project and folder |
| GET | `/api/v1/drive/callback` | Receives Google's authorization result using expiring, single-use state and PKCE |
| DELETE | `/api/v1/drive` | Removes the local connection and cancels pending authorization |

Disconnecting stops future imports and keeps existing WattReady reports. To revoke the Google grant itself, remove access from the Google account's third-party connections.

## Hosting and review boundaries

The importer runs on a bounded interval while the backend is awake. Imports reuse WattReady’s PDF size and storage limits. The app persists the encrypted refresh token, per-file version records, scan cursor, and review queue in SQLite. No file data, Google access token, or refresh token is exposed to the browser.

Render Free can sleep and discard local files, including the connection and queue. It supports a best-effort test preview. An always-on backend with durable storage is needed for dependable unattended import and review. Imported reports still leave operator decisions and utility submission under human control.
