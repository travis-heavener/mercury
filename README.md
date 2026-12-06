<div align="center">
    <img src="website/og-image.jpg" width="300" height="158" alt="Mercury Banner">
    <br>
    <a href="https://opensource.org/licenses/MIT"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License"></a>
    <img src="https://img.shields.io/badge/Language-C%2B%2B20-blue" alt="C++20">
    <img src="https://img.shields.io/github/downloads/travis-heavener/mercury/total?style=flat&color=orange&label=Downloads" alt="Downloads">
    <img src="https://img.shields.io/github/stars/travis-heavener/mercury?style=flat&label=Stars&color=orange" alt="Stars">
    <br>
    <h1>Mercury</h1>
    <a href="https://github.com/travis-heavener/mercury/actions/workflows/build.yml"><img src="https://github.com/travis-heavener/mercury/actions/workflows/build.yml/badge.svg" alt="Build Status"></a>
    <a href="https://github.com/travis-heavener/mercury/actions/workflows/website-deploy.yml"><img src="https://github.com/travis-heavener/mercury/actions/workflows/website-deploy.yml/badge.svg" alt="Deploy Status"></a>
    <h3><em>A lightweight, high-performance HTTP server for Linux and Windows</em></h3>
    <p>Project by <a href="https://github.com/travis-heavener">Travis Heavener</a> &bull; <a href="https://mercury.wowtravis.com">mercury.wowtravis.com</a></p>
</div>

---

Mercury is a lightweight, configurable HTTP web server implemented in modern C++20. Designed as an efficient alternative to heavyweight servers like Apache, it combines low memory utilization with modern protocol features, streaming compression, dynamic CGI scripting, and robust security defaults.

## Key Features

- **Blazing Fast & Low Memory**: Delivers over 114,000 req/sec with sub-millisecond (0.2 ms) p50 latency on Linux (up to 160,000+ req/sec on bare-metal), using 61–64% less memory than Apache and Nginx on Windows.
- **First-Class Windows & Linux Parity**: Standalone executables with zero external runtime DLL dependencies. Matches Nginx throughput on Windows at roughly one-third the memory footprint (7.1 MB idle).
- **Streaming Compression**: Dynamic, on-the-fly compression supporting **Brotli**, **Zstandard**, **Gzip**, and **Deflate** statically built-in with zero module compilation.
- **PHP FastCGI & CGI**: Persistent FastCGI gateway communicating directly with auto-managed PHP-FPM pools (Linux) or persistent `php-cgi` (Windows), with zero disk I/O and legacy RFC 3875 CGI fallback.
- **Interactive CLI & Rollback-Safe Updates**: Built-in interactive console for live metrics and routing inspection, paired with an automated updater (`conf/update.py`) providing atomic, rollback-safe XML config reconciliation.
- **Protocol Support**: Full HTTP/1.1 (keep-alive, pipelining, chunked transfer encoding) with backward-compatible HTTP/1.0 and HTTP/0.9 handlers.
- **Modern TLS**: TLS 1.3 encryption powered by OpenSSL with self-signed certificate automation.
- **Flexible XML Configuration**: Path-based routing rules, regex URL rewrites, HTTP redirects (301/302/308), CIDR/IP access control lists, and custom status pages.
- **Privacy First**: Zero telemetry, no external calls, and built-in DNT/Sec-GPC client IP bit-masking and hashing.
- **Privilege Separation**: Safely drops root privileges when started via `sudo` or `doas` after binding privileged ports, preserving invoking user ownership on logs and temp files.

---

## Table of Contents

- [About](#about)
- [Performance](#performance)
- [Getting Started](#getting-started)
    - [Configuration](#config-files)
    - [Logging](#log-files)
    - [Setting Up PHP](#setting-up-php)
    - [TLS Certificates](#tls-certs)
    - [Interactive CLI](#cli)
    - [Updating Mercury](#updating-mercury)
    - [Troubleshooting](#troubleshooting)
- [For Developers](#for-developers)
- [Privacy Commitment](#privacy-commitment)
- [Contributing](#contributing)
- [License](#license)
- [Support Mercury](#support-mercury)

---

## About

### Performance

The following measurements compare Mercury, Apache, and Nginx under the benchmark conditions listed below:

#### Linux (Ubuntu 24.04.5 LTS x86_64, glibc)

| Metric | Mercury (v0.42.1) | Apache (2.4.58) | Nginx (1.24.0) | Comparison (vs. Apache) |
|---|---|---|---|:---:|
| **Avg. Idle Memory** | **3.1 MB** | 3.0 MB | 4.6 MB | Mercury is 2% heavier |
| **Avg. Load Memory** | **4.9 MB** | 5.0 MB | 4.8 MB | **Mercury is 2% lighter** |
| **Avg. Peak Memory** | **5.0 MB** | 5.1 MB | 4.8 MB | **Mercury is 1% lighter** |
| **Req / Second (1 KB)** | **79,787 rps** | 32,134 rps | 95,106 rps | **Mercury is 148% faster** |
| **Avg. Latency (mean)** | **0.5 ms** | 1.5 ms | 0.6 ms | **Mercury is 64% lower** |
| **Avg. Latency (p50)** | **0.3 ms** | 1.4 ms | 0.4 ms | **Mercury is 76% lower** |
| **Avg. Latency (p99)** | **2.9 ms** | 3.2 ms | 3.1 ms | **Mercury is 9% lower** |

Comparison uses Apache as baseline when present, otherwise Nginx.

#### Windows (x64)

| Metric | Mercury (v0.42.1) | Apache (2.4.55) | Nginx (1.31.10) | Comparison (vs. Apache) |
|---|---|---|---|:---:|
| **Avg. Idle Memory** | **7.0 MB** | 19.7 MB | 25.8 MB | **Mercury is 64% lighter** |
| **Avg. Load Memory** | **9.2 MB** | 22.8 MB | 26.0 MB | **Mercury is 60% lighter** |
| **Avg. Peak Memory** | **9.3 MB** | 23.8 MB | 26.0 MB | **Mercury is 61% lighter** |
| **Req / Second (1 KB)** | **11,446 rps** | 4,885 rps | 11,435 rps | **Mercury is 134% faster** |
| **Avg. Latency (mean)** | **4.3 ms** | 8.8 ms | 4.4 ms | **Mercury is 51% lower** |
| **Avg. Latency (p50)** | **3.7 ms** | 5.6 ms | 3.8 ms | **Mercury is 34% lower** |
| **Avg. Latency (p99)** | **14.7 ms** | 34.1 ms | 14.1 ms | **Mercury is 57% lower** |

Comparison uses Apache as baseline when present, otherwise Nginx.

*Baseline averages across 5 trials over loopback using tests/conf_files/benchmark; tool=python, concurrency=50, duration=10s, payload=1024 bytes, threaded worker limit=60. Memory sums resident memory across parent and child processes (proportional PSS on Linux to avoid double-counting shared pages); CI results are host-dependent.*

---

## Getting Started

### Running Mercury

Download the latest release archive from [mercury.wowtravis.com](https://mercury.wowtravis.com) or the [Releases](https://github.com/travis-heavener/mercury/releases) page.

For ARM64, choose `Linux_arm64_<version>.tar.gz` for glibc Linux or `Windows_arm64_<version>.zip` for Windows on GitHub Releases.

On Alpine and other musl distributions, download `Linux_musl_x86_64_<version>.tar.gz` or `Linux_musl_arm64_<version>.tar.gz` from GitHub Releases and use the updater bundled with that archive.

- **Linux**: `./bin/mercury [options]`
- **Windows**: `bin\mercury.exe [options]`

Common options:

- `-c, --config <file>`: Specify path to configuration file (defaults to `conf/mercury.conf`)
- `-h, --help`: Display usage and command-line options
- `-p, --port <port>`: Override HTTP port
- `-r, --root <path>`: Override document root directory
- `-t, --test` (also `--test-config`): Test configuration file syntax and exit
- `-v, --version`: Display version information

> [!NOTE]
> All versions before `v1.0.0` are pre-releases. Pre-release updates may introduce breaking changes or configuration adjustments between versions, so be sure to consult [`CHANGELOG.md`](CHANGELOG.md) when upgrading. If you encounter any unexpected behavior, please [open an issue](https://github.com/travis-heavener/mercury/issues).

### Config Files

- `conf/mercury.conf`: Primary server configuration (ports, document root, security modes, match rules, rewrite/redirect directives).
- `conf/mimes.conf`: MIME type mapping table.
- Default templates are located in `conf/default/`.

> [!TIP]
> Always review [`CONFIG.md`](CONFIG.md) when setting up configuration files—it provides thorough documentation of each configuration setting, including accepted values and usage examples. If you use hashed IP logging (`GPCHashed` or `Hashed`), remember to change the `ClientSecurityIPSalt` node in `conf/mercury.conf` to a unique secret string to properly salt anonymous GPC hash entries.

### Log Files

Mercury automatically creates a `logs/` directory upon startup:
- `logs/access.log`: Processed requests with client IP, timestamp, method, path, status, and HTTP version.
- `logs/error.log`: Diagnostic, socket, and CGI error logs.

### Setting Up PHP

Mercury supports PHP via persistent **FastCGI** (recommended) and traditional **CGI**:

- **FastCGI / PHP-FPM (Recommended)**:
  1. In `conf/mercury.conf`, set `<EnableFastCGI> on </EnableFastCGI>`.
  2. Mercury automatically auto-detects the newest installed PHP-FPM UNIX domain socket on Linux (`/run/php/*.sock`) or connects to `127.0.0.1:9000` on Windows.
  3. Custom sockets or addresses can be configured via `<FastCGIAddress>` (e.g. `unix:/run/php/php8.3-fpm.sock` or `127.0.0.1:9000`).
  4. On Windows, run `php\start_fastcgi.bat` or `php\php-cgi.exe -b 127.0.0.1:9000`.

- **Legacy PHP-CGI**:
  1. Start Mercury and type `php:init` in the interactive console to automatically download and configure `php-cgi`.
  2. In `conf/mercury.conf`, set `<EnablePHPCGI> on </EnablePHPCGI>`.

### TLS Certs

Self-signed TLS 1.3 certificates can be generated with a single command:
- **Linux**: Run `conf/ssl/makecert.sh` (or `make cert` in the source repository).
- **Windows**: Run `conf/ssl/makecert.ps1` (ensure OpenSSL is installed).
- Certificates are saved to `conf/ssl/cert.pem` and `conf/ssl/key.pem`.
- Enable TLS by setting `<TLSPort> 443 </TLSPort>` (or another port) in `conf/mercury.conf`.

### CLI

Once Mercury is running in a terminal, enter commands at the `< ` prompt (case-insensitive, brackets indicate optional arguments):

| Command / syntax | Aliases | Action |
|---|---|---|
| `help` | `?` | List available console commands |
| `clear` | `cls` | Clear terminal output |
| `config` | `conf` | Show active server configuration |
| `stats` | `status`, `metrics`, `info`, `uptime` | Show uptime, connection, worker, and traffic metrics |
| `routes` | `rules` | Show configured Match, Redirect, and Rewrite rules |
| `tls` | `cert` | Show TLS settings and certificate metadata |
| `logs [access\|error] [n]` | `tail` | Show last `n` log lines (default: `access`, 10 lines) |
| `mimes [query]` | `mime` | List or filter configured MIME mappings |
| `php:init` | `phpinit` | Initialize PHP environment |
| `ping` | — | Print `Pong!` |
| `pwd` | — | Print configured document root directory |
| `version` | `ver` | Show Mercury version and capabilities |
| `donate` | `fund` | Display project support link |
| `exit` | `quit`, `q` | Gracefully shut down Mercury |

#### Linux: Console Controls

On Linux, the interactive console supports these editing shortcuts:

| Shortcut | Action |
|---|---|
| Ctrl+Left / Ctrl+Right | Move cursor backward / forward by word |
| Ctrl+Backspace | Delete previous word |
| Ctrl+Delete | Delete next word |
| Tab / Tab twice | Auto-complete command or target / list matches |
| Up / Down | Navigate command history |
| Left / Right, Backspace, Del | Standard character movement and deletion |
| Ctrl+L | Clear screen and redraw input |
| Ctrl+C | Shut down Mercury |

Tab completion matches command names and `logs` targets (`access`/`error`). If your terminal does not send distinct codes for Ctrl+Backspace, use Ctrl+W instead.

### Updating Mercury

While Python is not required to run Mercury, users with Python 3 installed can use the included update script for automated, rollback-safe upgrades:

```bash
# Linux
python3 conf/update.py

# Windows
python conf\update.py
```

The updater safely stages the latest release in an isolated temporary directory, creates a timestamped backup of your configuration (`conf/mercury.conf.bak.<timestamp>`), reconciles any newly introduced XML settings without overwriting your custom ports, rules, or security salts, validates the updated binary syntax w/ `-t`, and automatically rolls back if syntax verification fails.

The updater also installs the archive's copy of `conf/update.py` and restores the previous copy if installation rolls back.

#### Recovering from an archive checksum mismatch on x64

Updaters from before v0.42.0 can mistakenly pick an ARM64 archive on x64. Older upgrades also left `conf/update.py` in place, so your installation can still have that script even if Mercury reports v0.42.0 or later. Use `--archive` to select the correct build explicitly.

Stop Mercury and download the x64 archive for your target version from [GitHub Releases](https://github.com/travis-heavener/mercury/releases). For v0.42.1, use `Linux_v0_42_1.tar.gz` (x86_64 glibc) or `Windows_v0_42_1.zip` (x64). Compare its SHA-256 digest with the release notes, then run the appropriate command from your existing installation:

```bash
# Linux
python3 conf/update.py --archive /path/to/Linux_v0_42_1.tar.gz

# Windows
python conf\update.py --archive "C:\path\to\Windows_v0_42_1.zip"
```

Extract the verified archive and copy its `conf/update.py` over the copy in your existing installation. The older updater leaves that file in place during an upgrade. Use the new copy for future automatic updates. It selects the archive for your architecture and, on Linux, your libc.

### Troubleshooting

- **Linux (glibc mismatch)**: Prebuilt binaries are compiled against glibc 2.35 (Ubuntu 22.04). If you encounter `SIGFPE` or dynamic loader errors on older distributions, build from source via `make linux`.
- **Windows SmartScreen**: Select **More info** $\rightarrow$ **Run anyway** if prompted by Microsoft Defender SmartScreen on unsigned binaries.
- **PowerShell Execution Policy**: If `.ps1` scripts are blocked on Windows, run:
  ```powershell
  Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
  ```
- **Port Conflicts**: Ensure ports 80/8080 and 443/8081 are not already bound by another web server.
- **Configuration & XML Errors**: If Mercury fails to start due to a malformed configuration file, it pinpoints the exact XML syntax error along with line and column numbers. Ensure all opening tags match their closing tags and that required configuration directives are present.

---

## For Developers

Developers and automated agents should reference [`AGENTS.md`](AGENTS.md) and the [`agents/`](agents/) directory for architecture breakdowns, testing specs, and engineering conventions.

### Quick Build Commands

```bash
make clean      # Clean previous build artifacts
make libs       # Install build dependencies and build static libraries
make linux      # Compile bin/mercury OR bin/mercury-musl (see below)
make windows    # Cross-compile bin/mercury.exe
```

`make linux` produces `bin/mercury` on glibc and `bin/mercury-musl` on musl. On minimal Alpine, install Bash and Make first with `apk add bash make`. Use a matching container to build for a different libc.

Run `make libs` again after switching architecture or libc, or when upgrading from a lockfile that lacks a libc identifier.

Use `make windows` to build `bin/mercury.exe` or `make all` to build both targets. On ARM64 and musl hosts, `make all` defaults to Linux-only if the Windows compiler is missing. To cross-build for Windows ARM64, put LLVM-MinGW on `PATH` before running `make libs`.

```bash
bash build_tools/build/install_llvm_mingw.sh "$PWD/build/llvm-mingw"
export PATH="$PWD/build/llvm-mingw/bin:$PATH"
```

CI builds glibc and Windows binaries on Ubuntu 22.04 and builds and tests musl binaries in Alpine containers. Both use native x86_64 and ARM64 runners.

- **Debug Builds**: Run `DEBUG=1 make -B` to compile with `-g -O0` with unoptimized debug symbols.
- **Running Tests**: Run `python3 tests/run.py` to execute the JSON test cases and socket wire regressions (requires `brotli`, `zstandard`, `psutil`, and generated TLS certs via `make cert`).
- **Musl Tests**: Run `MERCURY_BIN=bin/mercury-musl python3 tests/run.py` in a musl environment.
- **Multi-Distro Testing**: Run `make docker_tests` to execute tests across various glibc containers.

See [`agents/WORKFLOWS.md`](agents/WORKFLOWS.md) and [`agents/TESTING.md`](agents/TESTING.md) for complete runbooks.

### Website Documentation

The website's configuration reference is generated from `CONFIG.md`. To rebuild it locally:

```bash
python3 -m pip install -r build_tools/docs/docs-requirements.txt
python3 build_tools/docs/make_docs.py
```

Open `website/docs/index.html` to preview it. The website workflow regenerates the reference before deployment.

---

## Privacy Commitment

Mercury values user privacy and adheres to strict standards:
- **Zero Telemetry**: Mercury never collects personal data, telemetry, or analytics.
- **Minimal Network Calls**: The only outbound connection is an optional startup version check to `mercury.wowtravis.com` (which can be disabled via `<StartupCheckLatestRelease> off </StartupCheckLatestRelease>`), plus `php.net` during Windows `phpinit`.
- **DNT / Sec-GPC Compliance**: Client IPs in `access.log` can be automatically bit-masked or salted/hashed when `Do-Not-Track` or `Sec-GPC` headers are detected (configured via `<ClientSecurityMode>`). Review [`CONFIG.md`](CONFIG.md) for configuration guidance, and be sure to change `<ClientSecurityIPSalt>` to your own unique secret value when using hashed IP logging.

---

## Contributing

Contributions, bug reports, and pull requests are welcome! See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`agents/CONVENTIONS.md`](agents/CONVENTIONS.md) for contribution guidelines and coding standards.

---

## Changelog

See [`CHANGELOG.md`](CHANGELOG.md) for version release notes and history.

---

## Credits

See [`CREDITS.md`](CREDITS.md) for project contributors and third-party library licenses.

---

## Support Mercury

If you find Mercury helpful, consider giving it a star on [GitHub](https://github.com/travis-heavener/mercury)!

Contributions help cover hosting costs and support ongoing open-source development:

[![Buy Me A Coffee](https://www.buymeacoffee.com/assets/img/custom_images/orange_img.png)](https://wowtravis.com/support)
