# Google Cloud OAuth Setup Guide

Using your own free Google Cloud OAuth Client ID is the **recommended long-term configuration** for daily Google Drive usage on Linux. It avoids `rclone`'s shared public client rate limits and keeps your Drive API quota dedicated to your own account.

---

## Step-by-Step Setup (~3 Minutes, One Time)

1. **Open Google Cloud Console:**
   Navigate to [https://console.cloud.google.com/](https://console.cloud.google.com/) and sign in with your Google account.

2. **Create a Project:**
   - Click the project selector dropdown at the top bar → **New Project**.
   - Name it something clear (e.g., `gdrive-linux`) and click **Create**.
   - Make sure the new project is selected in the top bar.

3. **Enable the Google Drive API:**
   - Go to **APIs & Services → Library** (or visit [Drive API in Library](https://console.cloud.google.com/apis/library/drive.googleapis.com)).
   - Search for **Google Drive API**, open it, and click **Enable**.

4. **Configure the OAuth Consent Screen:**
   - Go to **APIs & Services → OAuth consent screen** (or **Google Auth Platform → Branding / Audience** in newer Cloud Console layouts).
   - Choose **External** (unless you are using a private Google Workspace org and want **Internal**).
   - Fill in the required fields (App name: e.g., `gdrive-linux`, User support email & Developer contact email: your Gmail).
   - Keep publishing status as **Testing** (you do *not* need to submit for Google verification for personal use).
   - Under **Audience / Test users**, click **Add users** and add your Google account email (e.g., `emmaka993@gmail.com`), then save.

5. **Create Desktop OAuth Credentials:**
   - Go to **APIs & Services → Credentials → + Create Credentials → OAuth client ID** (or **Google Auth Platform → Clients → Create Client**).
   - Set **Application type** to **Desktop app**.
   - Give it a name (e.g., `Ubuntu Desktop`) and click **Create**.
   - Copy the **Client ID** (it ends in `.apps.googleusercontent.com`) and the **Client Secret**.

6. **Authorize in `gdrive-linux`:**
   - Paste the **Client ID** and **Client Secret** into the `gdrive-linux` Setup Wizard (or pass them to `gdrive-linux setup`).
   - Click **Sign in with Google**, complete the browser flow, and click through Google's *"Google hasn't verified this app"* warning by clicking **Continue** (expected for personal apps in Testing mode).

---

## Troubleshooting OAuth Errors

### `Error 401: invalid_client`
- **Wrong Client ID format:** Confirm your Client ID ends with `.apps.googleusercontent.com` and wasn't truncated or mixed up with your Project Number or Client Secret.
- **Wrong Application Type:** Creating a *Web application* client without `http://127.0.0.1` redirect URIs or using a deleted client causes `invalid_client` or redirect mismatches. Always select **Desktop app**.
- **GNOME Online Accounts vs. `gdrive-linux`:** If you saw `Error 401: invalid_client` inside Ubuntu Settings → Online Accounts, that comes from GNOME's deprecated Google client, not `gdrive-linux`.

### `Error 403: access_denied`
- Your Google Cloud OAuth consent screen is in **Testing** mode and the Google account you signed in with is not listed under **Test users**. Add your email address in **OAuth consent screen / Audience → Test users** and retry.

### Token Refresh Behavior
- Note: Google Cloud apps in **Testing** mode issue refresh tokens that expire after **7 days** unless you either re-authorize quickly in `gdrive-linux` (`Setup Wizard → Sign in with Google`) or set the project to Internal (Workspace only). Re-authorizing takes one click in the wizard and preserves all mount/cache settings.
