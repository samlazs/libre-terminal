# Libre Chat (optional, experimental)

Libre Chat is an optional chat drawer built on the open Nostr protocol, opened from the **Chat** button in the top bar. You can keep it docked on the right (drag the edge to resize) or pop it out into a movable, resizable floating window.

It is off every time Libre Terminal starts: nothing connects to any relay until you open **Chat** and enable it. Default relays (four public relays) can be changed in **Chat › Settings**.

## How it works

- **Contacts first:** The **Chats** tab lists your **People** above **Rooms**, with a quick box to open anyone by name, chat address (`npub`), contact card, room invite, or `#room` name. Your display name sits in the top bar with a **Change name** button.
- **Contact cards:** Open **Contacts › Show my card** to share a QR code or link (`ltcontact1…`). Pasting someone's card adds them and can send a short hello so they add you back automatically. Use **Reset card** to rotate it.
- **Message requests:** Messages from strangers wait in a separate **Message requests** list as plain text with no clickable links until you **Accept**, **Ignore**, or **Block**. In **Chat › Settings** you can switch stranger handling to drop them silently or let them straight in.
- **Your own rooms:** The Global room acts as an open lobby (posts run a short proof of work to slow down spam). You can also join named rooms or create a private room and share its invite code (`ltroom1…`) so only people with the code can read or post. To revoke access to a private room, create a new one.
- **Open or closed chats:** In **Chat › Settings**, flip any chat between **Open** and **Closed**. Closed chats download nothing unless you set **Notify while closed** to **Mentions** or **All**.
- **Ticker and card sharing:** Type `$AAPL` to link directly to a security in the terminal, or click **+ Card** to attach a card from the built-in dashboard you are viewing. Unknown card IDs or malformed tickers stay inert plain text.
- **Edit, unsend, search, and export:** Edit or unsend direct messages on a best-effort basis (recipients who already received them may keep the original). Search messages stored on your machine, and export any room or DM thread as CSV or JSON (public keys and text only, never your secret key).
- **Local moderation:** There are no central moderators. Mute users, hide single messages, or mute words locally (**Chat › Settings › Muted** manages and undoes them), close chats, or raise your proof-of-work minimum.

## Encryption, privacy, and backups

- **Libre Terminal only:** Room messages are encrypted to the room key and posted under one-time keys so relays and other Nostr apps see only opaque events. Direct messages use end-to-end encryption with a Libre Terminal key layer. There is no public profile; your display name travels only inside encrypted messages.
- **Local key storage:** Your key and private-room codes live in `local/chat/`, protected at rest by Windows account encryption (or passphrase-encrypted `ncryptsec` on macOS/Linux). Secret keys never leave the local Python server and never reach the browser or logs.
- **Moving computers:** Because a Windows-protected key only opens under the same Windows account, back it up via **Chat › Settings › Export ncryptsec** before switching accounts or machines, then import it there.
- **Compliance and limits:** Global and named rooms are readable by anyone running Libre Terminal, and room messages are permanent (deletion requests are advisory only). Relays see your IP address while connected. Remote URLs are shown as links and never auto-loaded as images. **Do not use Libre Chat for business communications at regulated firms.**

[Back to README](../README.md)
