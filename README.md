# TwinCAT ADS

[![GitHub Release][releases-shield]][releases]
[![GitHub Activity][commits-shield]][commits]
[![License][license-shield]](LICENSE)

[![hacs][hacsbadge]][hacs]
![Project Maintenance][maintenance-shield]

<!--
Uncomment and customize these badges if you want to use them:

[![BuyMeCoffee][buymecoffeebadge]][buymecoffee]
[![Discord][discord-shield]][discord]
-->

<!-- ha-marketplace:exclude-start -->

**✨ Develop in the cloud:** Want to contribute or customize this integration? Open it directly in GitHub Codespaces - no local setup required!

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/logsoft/homeassistant_twincat_ads?quickstart=1)

<!-- ha-marketplace:exclude-end -->

## ✨ Features

- **Symbol browser in the UI** — browse the PLC's variables as a tree or search them by path or comment, including
  struct members and array elements, and turn any of them into an entity. No YAML, no typing of index groups.
- **Push, not polling** — values arrive as ADS device notifications when they change, sampled at an interval you choose
  per value (default 500 ms).
- **Opt-in writes** — a value is read-only unless you show it as a switch or number; writes are checked against the
  range you set and the PLC type before anything is sent.
- **Follows the PLC** — reconnects on its own, marks entities unavailable while the PLC is unreachable or not in RUN,
  and resolves every value again after a download or online change.
- **No native dependencies** — an asyncio ADS client in pure Python, no pyads, no TwinCAT router on the Home Assistant
  host.

| Platform        | PLC types                                               | Writes |
| --------------- | ------------------------------------------------------- | ------ |
| `binary_sensor` | BOOL                                                    | no     |
| `switch`        | BOOL                                                    | yes    |
| `sensor`        | integers, REAL, LREAL, TIME/DATE (raw), STRING, WSTRING | no     |
| `number`        | integers, REAL, LREAL                                   | yes    |

## 🚀 Quick Start

### Step 1: Install the Integration

**Prerequisites:** Home Assistant 2026.11 or newer, which has the Marketplace built in (**Settings** → **Marketplace**).

In the Marketplace, open this repository and select **Download**. It loads right away, without a restart.

<!-- ha-marketplace:exclude-start -->

Click the button below to open this repository in the Marketplace:

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=logsoft&repository=homeassistant_twincat_ads&category=integration)

On a Home Assistant version before 2026.11, if this integration still supports it, install [HACS](https://hacs.xyz/) (Home Assistant Community Store) first, add this repository there as a custom repository, download it, and restart Home Assistant.

> [!NOTE]
> The My Home Assistant redirect will first take you to a landing page. Click the button there to open your Home Assistant instance.

<details>
<summary><strong>Manual Installation (Advanced)</strong></summary>

If you prefer not to use the Marketplace:

1. Download the `custom_components/twincat_ads/` folder from this repository
2. Copy it to your Home Assistant's `custom_components/` directory
3. Restart Home Assistant

</details>
<!-- ha-marketplace:exclude-end -->

### Step 2: Add a route on the PLC

ADS has no login of its own: a PLC only answers clients it has a **route** for. In TwinCAT XAE (or the TwinCAT router
on the PLC), add a static route:

- **AMS NetId:** the local NetId you will enter in Home Assistant, usually the Home Assistant IP followed by `.1.1`
  (for example `192.168.1.5.1.1`)
- **Address:** the IP address of Home Assistant
- **Transport:** TCP/IP

The integration deliberately does not create routes itself: that needs the PLC's administrator password, which the
ADS route protocol (UDP 48899) sends in clear text.

### Step 3: Add the integration

**Settings** → **Devices & services** → **Add integration** → **TwinCAT ADS**, then enter:

| Field            | Example            | Notes                                              |
| ---------------- | ------------------ | -------------------------------------------------- |
| Host             | `192.168.1.10`     | IP or host name of the PLC                         |
| AMS NetId of PLC | `192.168.1.10.1.1` | TwinCAT shows it under **System → Routes**         |
| AMS port         | `851`              | 851 = first TwinCAT 3 PLC runtime, 801 = TwinCAT 2 |
| Local AMS NetId  | `192.168.1.5.1.1`  | Pre-filled; must match the route from step 2       |
| TCP port         | `48898`            | ADS over TCP                                       |

The integration connects once to check the settings. The PLC's AMS NetId is the entry's unique ID, so the same PLC
cannot be added twice; **Reconfigure** changes the address later.

### Step 4: Add values with the browser

Open the integration → **Configure**:

- **Browse the PLC** shows every variable as a tree: programs and global variable lists, then structs (📁), arrays and
  their elements, one level per screen. ⬆ goes back up; long levels are split into pages of 100. Values already added
  are marked ✓ — choosing one edits it, choosing any other adds it. 🔒 marks variables the PLC keeps read-only, which
  can only become sensors. Without a connection the tree holds only the added values, so they stay editable.
- **Search for a variable** by path or comment — every word must match, e.g. `motor speed` — and pick from at most
  200 matches. A full path such as `MAIN.stMotor.nSpeed` jumps straight to the settings, and also works for variables
  the browser does not list.
- **Remove values** removes values and their entities.

The settings of a value: name, platform, change-check interval, and for numbers unit, device class, state class,
scale/offset (`shown = PLC value × scale + offset`) and — for a number entity — minimum, maximum and step. Each change
reconnects the entry once.

## 🔒 Security model

- ADS/TCP (port 48898) is **unauthenticated and unencrypted**. The route on the PLC is the only access control. Keep
  PLCs in a separate network segment and allow 48898 only from the Home Assistant host.
- Nothing is written unless you chose a switch or number for that value. Writes are range- and type-checked;
  symbols TwinCAT marks read-only can only become sensors.
- No credentials are stored. Diagnostics redact the host and the local NetId.
- Every frame from the PLC is parsed with bounds checks and a size cap; a malformed frame closes the connection.
- Secure ADS (TLS, port 8016) is not supported yet.

## 🛠️ Troubleshooting

| Message                                                               | Cause                                                                   |
| --------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| _The PLC closed the connection or reported a missing route_           | No route for the local AMS NetId, or the NetId/IP of the route is wrong |
| _Nothing answers on this AMS port_                                    | Wrong AMS port, or the PLC runtime is not started                       |
| Entities unavailable, log: _The PLC is not running_                   | The PLC is in STOP/CONFIG; they return when it is in RUN                |
| One entity unavailable, log: _… is unavailable: not found on the PLC_ | The variable was renamed or removed; edit or remove the value           |
| One entity unavailable, log: _… now has type …_                       | The variable's type changed; remove the value and add it again          |

Only one client per AMS NetId can be connected to a PLC: do not run Home Assistant Core's `ads` integration (or a
second Home Assistant) with the same local NetId.

Debug logging:

```yaml
logger:
  logs:
    custom_components.twincat_ads: debug
```

Settings → Devices & services → TwinCAT ADS → ⋮ → **Download diagnostics** shows the connection state, the configured
values and which of them the PLC does not offer.

## ⚠️ Limitations (0.1.0)

- One PLC runtime (AMS port) per entry; add an entry per runtime.
- Supported value types: BOOL, integer types, REAL, LREAL, STRING, WSTRING; TIME, TOD, DATE, DT and LTIME as raw
  integers. Pointers, references, interfaces and whole structs/arrays are not values; their members are.
- The browser expands at most 64 elements per array and 50 000 values in total; type a full path for anything beyond.
- Before 1.0.0, breaking changes can happen; they are listed in the release notes.

## ✅ What has been tested

- Automated: the ADS client against a fake TwinCAT PLC (framing, notifications, symbol and data type upload,
  reconnects, online change), a seeded fuzz test of every parser, and the config flow, browser and entities against
  the same fake.
- Against a real PLC: **not yet** — this section will list the PLC and TwinCAT version once tested.

<!-- ha-marketplace:exclude-start -->

## 🤝 Contributing

Contributions are welcome! Please open an issue or pull request if you have suggestions or improvements.

You have two options to set up a development environment — expand below for full details.

<details>
<summary><strong>Development Setup</strong></summary>

Both options provide the same fully-configured environment with Home Assistant, Python 3.14, Node.js LTS, and all necessary tools.

### Option 1: GitHub Codespaces (Recommended) ☁️

Develop directly in your browser without installing anything locally!

1. Click the green **"Code"** button in this repository
2. Switch to the **"Codespaces"** tab
3. Click **"Create codespace on main"**
4. **Wait for setup** (2-3 minutes first time) — everything installs automatically
5. **Review and commit** your changes in the Source Control panel (`Ctrl+Shift+G`)

> [!TIP]
> Codespaces gives you **60 hours/month free** for personal accounts. When you start Home Assistant (`script/develop`), port 8123 forwards automatically.

### Option 2: Local Development with VS Code 💻

#### Prerequisites

You'll need these installed locally:

- **A Docker-compatible container engine** — see options by platform:

  | Option                                                                                                                   | 🍎 macOS | 🐧 Linux | 🪟 Windows | Notes                                                                                                                                                                                                                                     |
  | ------------------------------------------------------------------------------------------------------------------------ | :------: | :------: | :--------: | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
  | [Docker Desktop](https://www.docker.com/products/docker-desktop/)                                                        |    ✅    |    ✅    |     ✅     | **Easiest starting point for all platforms.** GUI-based, well-documented, one installer. Uses WSL2 as default backend on Windows (Hyper-V also available). Installation requires admin rights; daily use does not. Free for personal use. |
  | [OrbStack](https://orbstack.dev/) ⭐                                                                                     |    ✅    |    —     |     —      | **Recommended for macOS** once Docker Desktop feels slow. Starts in ~2s, much lighter on RAM/CPU, full Docker API compatibility. Free for personal use.                                                                                   |
  | [Docker CE](https://docs.docker.com/engine/install/) (native) ⭐                                                         |    —     |    ✅    |     —      | **Recommended for Linux.** Install directly via your package manager — no VM, no GUI, no overhead. Free.                                                                                                                                  |
  | [WSL2](https://learn.microsoft.com/windows/wsl/install) + [Docker CE](https://docs.docker.com/engine/install/ubuntu/) ⭐ |    —     |    —     |     ✅     | **Recommended for Windows** once you're comfortable with WSL2. Docker runs natively inside WSL2 — no GUI overhead. Requires one-time WSL2 setup. Free.                                                                                    |
  | [Rancher Desktop](https://rancherdesktop.io/)                                                                            |    ✅    |    ✅    |     ✅     | Open source by SUSE. GUI-based, uses WSL2 on Windows. Good alternative to Docker Desktop. Free.                                                                                                                                           |
  | [Colima](https://github.com/abiosoft/colima)                                                                             |    ✅    |    ✅    |     —      | CLI-only, very lightweight. Good for terminal-focused workflows. Free.                                                                                                                                                                    |

- **VS Code** with the [Dev Containers extension](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-containers)
- **Git** — macOS and Linux usually have it already; see below if not, or to get a newer version:
  - **🍎 macOS:** The system Git (`xcode-select --install`) works fine. Recommended: `brew install git` ([Homebrew](https://brew.sh/)) for a current version.
  - **🐧 Linux:** Usually pre-installed. If not: `sudo apt install git` (or your distro's equivalent).
  - **🪟 Windows + WSL2 ⭐:** Install Git _inside WSL2_ with `sudo apt install git`. Git on Windows itself is not needed — VS Code clones and operates entirely within WSL2.
  - **🪟 Windows + Docker Desktop:** Install via `winget install Git.Git` or download [Git for Windows](https://git-scm.com/download/win).
- **Hardware** — the devcontainer runs a full Home Assistant instance including Python tooling:

  |          | Minimum    | Recommended                           |
  | -------- | ---------- | ------------------------------------- |
  | **RAM**  | 8 GB       | 16 GB or more                         |
  | **CPU**  | 4 cores    | 8 cores or more                       |
  | **Disk** | 10 GB free | 20 GB free (SSD strongly recommended) |

> [!TIP]
> **Not sure which Docker option to pick?** Start with [Docker Desktop](https://www.docker.com/products/docker-desktop/) — it works on all platforms, has a GUI, and needs no extra setup. The ⭐ options are faster alternatives once you're comfortable. macOS and Linux offer the best devcontainer experience — containers run with no extra VM layer and file I/O is fast. Windows works well too; this integration uses named container volumes (files live inside WSL2, not on the Windows drive) to keep performance acceptable.

> [!NOTE]
> **New to Dev Containers?** See the [VS Code Dev Containers documentation](https://code.visualstudio.com/docs/devcontainers/containers#_system-requirements) for system requirements and how to install the extension. **Once the extension is installed, you're done** — this repository already ships a complete devcontainer configuration. You don't need to follow the rest of the VS Code guide; the setup steps below are all that's needed.

#### Setup Steps

1. **Clone in a Dev Container:**

   **🍎 macOS / 🐧 Linux:** Clone the repository and open the folder in VS Code → click **"Reopen in Container"** when prompted (or `F1` → **"Dev Containers: Reopen in Container"**).

   **🪟 Windows:** In VS Code, press `F1` → **"Dev Containers: Clone Repository in Named Container Volume..."** and enter the repository URL. This keeps files inside WSL2 for best I/O performance.

2. Wait for the container to build (2-3 minutes first time)

3. **Review and commit** changes in Source Control (`Ctrl+Shift+G`)

4. **Start developing**:

   ```bash
   script/develop  # Home Assistant runs at http://localhost:8123
   ```

> [!NOTE]
> Both Codespaces and local DevContainer provide the exact same experience. The only difference is where the container runs (GitHub's cloud vs. your machine).

### Option 3: Without a Dev Container 🧑‍💻

Claude Code, Codex, OpenCode or GitHub Copilot can work on the repository directly — on your machine or in their
cloud environments. When a session starts, the agent's hook prepares the checkout: in a Claude Code cloud session it
installs everything by itself, and Codex cloud picks up the install command from `AGENTS.md`. Nothing has to be
configured in the cloud environment.

On your own machine, install [mise](https://mise.jdx.dev/getting-started.html) for the pinned tool versions (optional,
the scripts fall back to what is on your `PATH`) and run:

```bash
script/setup/bootstrap  # Python, the tools from mise.toml, Home Assistant and the test dependencies
script/develop          # Home Assistant runs at http://localhost:8123
```

</details>
<!-- ha-marketplace:exclude-end -->

---

## 🤖 AI-Assisted Development

> [!NOTE]
> **Transparency Notice:** This integration was developed with an AI coding agent (Claude Code).
>
> - **AI assistance:** predominant
> - **Human review:** not performed yet
> - **Automated tests:** unit tests of the ADS client and its parsers (with fuzzing), and integration tests of setup,
>   browser and entities against a fake TwinCAT PLC
> - **Real-device or service testing:** not performed yet
> - **Work behind it:** not stated
> - **Maturity and known limitations:** 0.1.0, see _Limitations_ above
>
> If you encounter unexpected behavior, please [open an issue](../../issues) on GitHub.

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

---

**Made with ❤️ by [@logsoft][user_profile]**

---

---

[commits-shield]: https://img.shields.io/github/commit-activity/y/logsoft/homeassistant_twincat_ads.svg?style=for-the-badge
[commits]: https://github.com/logsoft/homeassistant_twincat_ads/commits/main
[hacs]: https://www.hacs.xyz/docs/marketplace/
[hacsbadge]: https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge
[license-shield]: https://img.shields.io/github/license/logsoft/homeassistant_twincat_ads.svg?style=for-the-badge
[maintenance-shield]: https://img.shields.io/badge/maintainer-%40logsoft-blue.svg?style=for-the-badge
[releases-shield]: https://img.shields.io/github/release/logsoft/homeassistant_twincat_ads.svg?style=for-the-badge
[releases]: https://github.com/logsoft/homeassistant_twincat_ads/releases
[user_profile]: https://github.com/logsoft

<!-- Optional badge definitions - uncomment if needed:
[buymecoffee]: https://www.buymeacoffee.com/jpawlowski
[buymecoffeebadge]: https://img.shields.io/badge/buy%20me%20a%20coffee-donate-yellow.svg?style=for-the-badge
[discord]: https://discord.gg/Qa5fW2R
[discord-shield]: https://img.shields.io/discord/330944238910963714.svg?style=for-the-badge
-->
