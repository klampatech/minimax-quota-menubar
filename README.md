# MiniMax Quota — macOS menu bar app

A macOS menu bar app that shows how much MiniMax Token Plan quota you have
left, for **both** of your API keys, and pops a notification when you get near
exhaustion. No more refreshing the browser.

```
MM 47%        ← in the menu bar: the worst remaining quota across both keys
```

Click it for the full picture:

```
bucket-a 5h interval exhausted
─────────────────────────────
bucket-a
  5h interval  ░░░░░░░░░░    0%   (resets in 4h 19m)
  weekly       ∞  ∞           (unlimited)
─────────────────────────────
bucket-b
  5h interval  ███████░░░   72%   (resets in 4h 19m)
  weekly       █████░░░░░   46%   (resets in 2d 8h)
─────────────────────────────
Refresh now
Quit MiniMax Quota
```

## Two ways to get the data

### 1. `source: "api"` — poll MiniMax directly

Uses the MiniMax **Token Plan** quota endpoint:

```
GET https://api.minimax.io/v1/coding_plan/remains
Authorization: Bearer <your token plan / subscription key>
```

This is a metadata call — it does not consume quota (verified: usage counters
are unchanged across repeated calls). It reports two independent windows per
key:

| Window | What it is |
| --- | --- |
| `5h interval` | the rolling ~5-hour budget |
| `weekly` | the 7-day budget |

The app shows the **worst** window across **both** keys in the menu bar, and
the full breakdown in the dropdown.

> **Important:** this endpoint needs your **Token Plan / Subscription key**
> (`sk-cp-…`), not a pay-as-you-go API key. MiniMax keeps the two credential
> sets separate — a pay-as-you-go key gets rejected with business code `1004`.
>
> Both `https://api.minimax.io` (global) and `https://api.minimaxi.com` (CN)
> are supported; set `base_url` per key if you need the CN endpoint.

### 2. `source: "proxy"` — read the local minimax-key-proxy

The `minimax-key-proxy` already polls every key in its pool and publishes the
quota state at `/v1/keys`:

```
GET http://<proxy-host>:8789/v1/keys
```

Point the app at that and **the API keys never have to be copied onto the
machine running the GUI**. The proxy talks to MiniMax; the app talks to the
proxy.

```json
{
  "source": "proxy",
  "proxy_url": "http://127.0.0.1:8789",
  "key_labels": ["bucket-a", "bucket-b"]
}
```

From another machine, use the proxy's Tailscale address
(`http://100.95.111.112:8789`).

## Notifications on macOS 26.2

Getting a banner to actually appear took some doing. What is measured on a
real MacBook (macOS 26.2, build 25C56, arm64):

| Backend | Result |
| --- | --- |
| `NSUserNotification` (what `rumps` wraps) | **Presents a banner attributed to MiniMax Quota** — `Presenting <NotificationRecord app:"com.klampatech.mmquota">` — as long as the bundle's signature verifies. Needs no user permission. |
| `UNUserNotificationCenter` (modern) | Works, and the banner is attributed to **MiniMax Quota**. Requires the user to approve the permission prompt. A *provisional* grant delivers notifications quietly — no banner, no sound. |
| `osascript -e 'display notification ...'` | Always presented (`Presenting ... as alert`) — but attributed to **Script Editor**. |

The app tries the `rumps` backend first (no permission needed, and the
banner carries the app's own name), then the modern API, then `osascript`
behind that, so *something* always reaches the screen.

Two things have to be true for the banner to carry this app's name:

1. **The bundle's code signature must verify.** A bundle that contains a
   symlink pointing outside itself cannot be sealed
   (`invalid destination for symbolic link in bundle`), and Notification
   Center then drops every alert with `app not found`. `tools/build_app.py`
   copies the interpreter, dylib, standard library and dependencies in as
   regular files and ad-hoc signs the result — `codesign --verify --deep
   --strict` passes. `install.sh` checks this and fails loudly if it does not.
2. **The permission prompt has to be requested after the app has launched.**
   macOS silently ignores an authorization request made before
   `NSApplication` has finished coming up, so the prompt never appears and
   the app stays unauthorised forever. The request is deferred by a few
   seconds for this reason.

The `rumps` backend needs neither of those, but the app still asks for
notification permission on first launch so the modern API is available too.

### The dropdown does not accumulate

`rumps` replaces the menu by *appending* to the underlying `NSMenu`
(`App.menu` → `Menu.update`), and it keys items by a sentinel, so the
"key already exists" guard never fires. Assigning a new menu on every poll
therefore leaves another full copy of the dropdown on screen — four copies
after six minutes, in the original report.

The menu is now cleared before it is rebuilt, and `rumps`' own default
`Quit` row is disabled (`quit_button=None`) so there is exactly one quit
entry. Regression-tested against the real `rumps` on the Mac: the item
count stays flat across repeated renders.

## Alerts

You get a macOS notification each time a window crosses one of these levels:

| Level | Fires when remaining drops to |
| --- | --- |
| 25% | 25% or below |
| 10% | 10% or below |
| 5% | 5% or below |
| 0% | exhausted (the window is spent) |

Rules that keep the alerts sane:

- **Each level fires once.** Sitting at 3% does not spam you.
- **Recovery re-arms.** Climb back 5+ points above a level and it can fire
  again if you fall back through it — so you get warned about a *new* drop,
  not the same one repeatedly.
- **Unlimited windows never alert.** A `∞` weekly budget is not a risk.
- **Exhaustion is called out loudly** ("EXHAUSTED — traffic on this key will
  fail until the window resets") and gets a sound.

## Install

On your Mac:

```bash
git clone <this-repo> minimax-quota-menubar
cd minimax-quota-menubar
./install.sh
```

The installer creates a virtualenv, installs `rumps` and
`pyobjc-framework-UserNotifications`, writes a config template, builds
`~/Applications/MiniMaxQuota.app`, and registers a launchd agent so it
starts at login. It finishes by verifying the bundle's signature and
taking one live quota reading, so a broken setup is caught at install
time rather than the first time you open the menu.

It also stops any instance that is already running before it rebuilds, and
checks afterwards that exactly one instance came back. That matters more
than it sounds: two instances put two status items in the menu bar, they
compete for the same `MM` title, and the dropdown you open is whichever
one rendered last — so a stray copy can silently replace the real quota
menu with its own.

The launch agent captures the app's output to `~/Library/Logs/MiniMaxQuota.out.log`
and `~/Library/Logs/MiniMaxQuota.err.log`, so a crash at startup leaves
something to read instead of vanishing silently.

The installer prefers [`uv`](https://docs.astral.sh/uv/getting-started/installer/)
because some macOS Python installs are broken in a way that breaks pip
itself: a mismatched `libexpat` makes `import plistlib` fail, which empties
`platform.mac_ver()`, which crashes pip's vendored `truststore`, and
`python -m venv` then dies at the `ensurepip` step. `uv` ships its own
interpreter and never calls `ensurepip`, so it sidesteps the whole problem.
The installer probes the system interpreters first and falls back to `uv`.

To read the quota from a `minimax-key-proxy` instead of polling MiniMax
directly — so no API keys live on this machine:

```bash
MINIMAX_PROXY_URL=http://100.95.111.112:8789 ./install.sh --source proxy
```

Then edit the config:

```bash
$EDITOR ~/.config/minimax-quota/config.json
```

Polling MiniMax directly:

```json
{
  "api_keys": [
    { "label": "bucket-a", "api_key": "sk-cp-...." },
    { "label": "bucket-b", "api_key": "sk-cp-...." }
  ],
  "thresholds": [25, 10, 5, 0],
  "interval_seconds": 120
}
```

Or reading from the proxy (no keys on the Mac):

```json
{
  "source": "proxy",
  "proxy_url": "http://127.0.0.1:8789",
  "key_labels": ["bucket-a", "bucket-b"],
  "thresholds": [25, 10, 5, 0],
  "interval_seconds": 120
}
```

Start it:

```bash
open ~/Applications/MiniMaxQuota.app
```

### Keeping the keys out of a plaintext file

Use the login keychain instead:

```bash
security add-generic-password -s minimax-quota -a bucket-a -w 'sk-cp-...'
security add-generic-password -s minimax-quota -a bucket-b -w 'sk-cp-...'
```

```json
{
  "api_keys": [
    { "label": "bucket-a", "keychain_service": "minimax-quota" },
    { "label": "bucket-b", "keychain_service": "minimax-quota" }
  ]
}
```

### Environment variables

If you do not want a config file at all, the app falls back to
`MINIMAX_API_KEY` and `MINIMAX_API_KEY_2` (labelled `bucket-a` / `bucket-b`).
A config file, if present, wins.

## Command line

The same logic runs headless — useful for scripting or checking the setup
without the GUI:

```bash
# Human-readable report
python3 -m mmquota

# JSON
python3 -m mmquota --json

# Poll every 60s and notify on crossings
python3 -m mmquota --watch 60 --notify

# Read from the proxy instead of MiniMax
python3 -m mmquota --source proxy

# Explicit config file
python3 -m mmquota --config /path/to/config.json
```

Example output:

```
worst: bucket-a 5h interval exhausted  [exhausted]

bucket-a
  5h interval  ░░░░░░░░░░    0%  resets in 4h 19m
  weekly       ∞     ∞  resets in 2d 8h

bucket-b
  5h interval  ███████░░░   72%  resets in 4h 19m
  weekly       █████░░░░░   46%  resets in 2d 8h
```

## Layout

```
mmquota/
  client.py       HTTP + payload parsing (MiniMax quirks live here)
  proxy_source.py read quota from the local proxy instead
  models.py       QuotaWindow / KeyQuota dataclasses
  thresholds.py   severity bands, alert levels, the crossing tracker
  status.py       fold every key into one worst-case view
  menu_model.py   menu content as plain data (platform independent)
  app.py          the rumps/pyobjc menu bar app
  poller.py       fetch -> classify -> track -> notify
  notifier.py     notification backends
  config.py       config file / env / keychain
  cli.py          headless CLI
tools/build_app.py  builds the .app bundle and the launchd plist
```

The platform-independent half (everything except `app.py`) is fully unit
tested; `app.py` is tested against a stubbed `rumps` so the suite runs
anywhere.

## Tests

```bash
python3 -m pytest tests -q
```

138 tests covering payload parsing, threshold tracking, the alert flow, menu
rendering, config loading, the proxy source, the app bundle builder and the
app's action wiring.

## Uninstall

```bash
./uninstall.sh
```

That removes the app bundle and the launch agent. Your config and keys are
left alone — delete `~/.config/minimax-quota/` by hand if you want them gone.

## Troubleshooting

**The menu bar shows `MM —`** — no data at all. Open the dropdown: errors are
listed at the bottom.

**`MiniMax rejected the key (1004)`** — that key is a pay-as-you-go key, or
it is expired. The quota endpoint only accepts Token Plan keys.

**`HTTP 401`** — same root cause, reported by the transport rather than the
business layer.

**`could not reach the proxy`** — the proxy is not running or the URL is
wrong. Check `curl http://127.0.0.1:8789/v1/keys`.

**No notifications** — check System Settings → Notifications. The app posts
via `rumps`, so the notification is attributed to MiniMax Quota. The first
alert after launch needs the app to be running as a normal GUI app; a
`launchd` agent without a Dock icon can still post them.

> **On macOS 26.2**, notifications go through the deprecated
> `NSUserNotification` API (via `rumps`), not Apple's current
> `UNUserNotificationCenter`. The modern framework fails for an unsigned app:
> every `requestAuthorization` and `addNotificationRequest` call returns
> `UNErrorDomain Code=1` and the authorization status stays
> `NotDetermined`, so nothing is ever shown. The deprecated API still
> delivers and is attributed to the app's bundle identifier.

> **The interpreter has to live inside the bundle.** Notification Center
> attributes an alert to the bundle that owns the running process. If the app
> is launched with an interpreter from outside `MiniMaxQuota.app`, it loses
> its bundle identifier and alerts are silently dropped. The build symlinks
> the interpreter to `MiniMaxQuota.app/Contents/MacOS/py` and the launcher
> runs it from there for exactly this reason.
