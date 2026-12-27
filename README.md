# OctoECon

OctoECon reads an Ecowitt GW3000 on the local network and writes two files
for other programs. `status.json` contains weather readings and sensor
metadata. `conky.txt` contains plain `key=value` lines. The first poll runs
immediately and the default interval is **10 seconds**.

The monitor makes a read-only HTTP request to `/get_livedata_info`. It needs
no cloud account, MQTT broker, gateway upload configuration or Conky installation.
The Conky dashboard is a separate project.

## Try it on Ubuntu

From a checkout on Ubuntu 24.04 (Noble) or 26.04 (Resolute), build and install
the architecture-independent package.

```bash
bash scripts/build-deb.sh
sudo apt install "./dist/octoecon_$(cat VERSION)_all.deb"
```

For updates through the signed
[OctoLeo APT feed](https://get.vastdevelopmentmethod.com/assets/install.html?owner=octoleo),
configure it once per machine. From a trusted checkout,
`sudo bash scripts/configure-vdm-apt.sh` verifies the signing key and sets
the native architecture automatically.

Even for a package marked `all`, use the native architecture shown by
`dpkg --print-architecture`. On amd64, check the OctoLeo entry in
`/etc/apt/sources.list.d/` to avoid requests for the `i386` index.
Keep the existing suite and keyring and use only one source.

- In the website’s `.sources` block, add `Architectures: amd64` above `Signed-By:` if missing.
- In `gitea.list`, put `arch=amd64` before `signed-by=` inside the brackets on the OctoLeo line.

Then run `sudo apt update && sudo apt install octoecon`.

Run the following commands as your normal desktop user. Enter the gateway's
LAN address when prompted. A single poll gives you both files to inspect
before enabling the service.

```bash
octoecon configure
octoecon run --once
octoecon status
cat "${XDG_CACHE_HOME:-$HOME/.cache}/octoecon/conky.txt"
octoecon enable --now
```

To try the monitor from source without installing anything, run
`./bin/octoecon configure` followed by `./bin/octoecon run`. Python 3.12 or
later and its standard library are sufficient. Use Ctrl+C to stop. The
packaged user service and the foreground monitor share settings, and only
one process can write to a cache directory at a time.

## Operation

| Task | Command |
| --- | --- |
| Set the gateway without a prompt | `octoecon configure --host 192.168.1.42` |
| Watch in the foreground | `octoecon run` |
| Start on login and start now | `octoecon enable --now` |
| Check the service and age of the last observation | `octoecon status` |
| Apply saved configuration changes | `octoecon restart` |
| Follow user service messages | `octoecon logs --follow` |
| Stop or start for this session | `octoecon stop` or `octoecon start` |
| Stop and turn off automatic startup | `octoecon disable --now` |
| Show options or version | `octoecon --help`, `man octoecon`, `octoecon --version` |

Use the IP or hostname of your gateway on a trusted LAN. HTTP is unencrypted.
The monitor connects directly and ignores proxies and redirects. The default
port is 80. The request timeout is 5 seconds. The monitor retries at the
normal interval after an error. It records the failure and logs changes in
connection state without printing gateway replies.

`configure` saves only the options you give it and keeps previous settings.
The same options on `run` apply for that run only. Use `octoecon configure -h`
for the complete list. The systemd unit runs under your own account.

## Files

| Default path | Contents |
| --- | --- |
| `~/.config/octoecon/config.json` | Saved host and any custom settings |
| `~/.cache/octoecon/status.json` | Versioned weather data and connection state |
| `~/.cache/octoecon/conky.txt` | Flat, unit-labelled keys, one per line |
| `~/.cache/octoecon/raw.json` | Optional, last successful gateway response for troubleshooting |

Absolute `XDG_CONFIG_HOME` and `XDG_CACHE_HOME` override these base directories.
Files are private to the user and replaced atomically, one file at a time.
When reading both outputs, match JSON `timestamp_utc` to text `updated_utc`.
To capture one diagnostic reply, stop any running service first and use
`octoecon run --once --raw`. The next run clears previous diagnostics. Raw
data may include local identifiers, so inspect it before sharing.

### Reading the JSON

`schema_version` is 1. The `dashboard` object groups normalized values
for applications. All of these groups exist, even when sensors are missing.

| Group | Fields |
| --- | --- |
| `outdoor` | `temperature_c`, `humidity_percent`, `dew_point_c`, `feels_like_c`, `apparent_temperature_c`, `wind_chill_c`, `heat_index_c`, `vpd_kpa` |
| `indoor` | `temperature_c`, `humidity_percent` |
| `solar` | `radiation_w_m2`, `illuminance_lux`, `uv_index` |
| `wind` | `speed_kmh`, `gust_kmh`, `direction_degrees`, `direction`, `daily_max_kmh`, `direction_10min_degrees` |
| `rain` | `source`, `rate_mm_h`, `event_mm`, `daily_mm`, `last_24h_mm`, `weekly_mm`, `monthly_mm`, `yearly_mm`, `total_mm` |
| `pressure` | `absolute_hpa`, `relative_hpa` |

A missing, ambiguous or unsupported measurement is `null`. A measured zero
remains numeric zero. For irradiance, select W/m² on the gateway. A lux reading
populates illuminance only. When both rain gauges are present, OctoECon uses
the WS90 piezoelectric series if it has any usable readings. Otherwise it uses
the conventional gauge. It never sums the two.

`available` identifies groups with a usable measurement in the last observation.
`sensors` contains the additional channels, battery codes, voltage and signal
information the gateway actually returns. It uses Ecowitt group and field
names and native units for these records, including optional soil, leak,
lightning, air quality and extra temperature sensors. Battery codes vary by
sensor. A code of `0` does not universally mean 0% charge. See the
[Ecowitt local HTTP protocol](https://oss.ecowitt.net/uploads/20260114/HTTP%20API%20interface%20Protocol%20%28Generic%29-%28V1.0.6-2026-1-14%29%20.pdf#page=4)
for the native fields.

### Freshness and outages

- `timestamp_utc` is the publication time. `observed_utc` is when the computer
  received the last usable response in this run. The gateway may repeat a
  sensor value between radio transmissions.
- `connection` reports the host, port, model when supplied, `connected`,
  `last_attempt_utc`, `last_success_utc`, `consecutive_failures`, `last_error`,
  `stale` and `stale_after_seconds`. A failed poll immediately clears
  `connected` and keeps the last observation with its original time. Readings
  become stale after three polling intervals by default (30 seconds).
- A successful poll replaces the entire observation, clears errors and resets
  the failure count. A sensor absent from the new response loses its previous
  value. Before the first success there are no readings.
- Consumers should check `connected`, `stale` and the age of `last_success_utc`.
  Recheck the age against the current clock because a stopped process cannot
  keep updating a file. `octoecon status` performs this check without polling.

For example, this reads recent solar irradiance, including a valid zero at
night, using the optional `jq` command.

```bash
jq -er '
  .connection as $c
  | select($c.connected and ($c.stale | not))
  | (now - ($c.last_success_utc | sub("\\.[0-9]+Z$"; "Z") | fromdateiso8601)) as $age
  | select($age >= 0 and $age < $c.stale_after_seconds)
  | .dashboard.solar.radiation_w_m2 | numbers
' "${XDG_CACHE_HOME:-$HOME/.cache}/octoecon/status.json"
```

### Reading the text file

The text file starts with `updated_utc`, `connected`, `stale`, `last_success_utc`
and `consecutive_failures`. Flags use `1` and `0`. Weather keys combine the
group and field, such as `outdoor_temperature_c`, `solar_radiation_w_m2`,
`wind_direction` and `rain_daily_mm`. The UV index key is `uv_index`.
Missing values are empty after the equals sign. If disconnected or stale,
all weather lines are empty. No Conky layout, markup or commands are included.

## Removal

```bash
octoecon disable --now
sudo apt remove octoecon
```

Removing the package leaves each user's settings and cached files in place.

## Tests and release

Run `python3 -m unittest discover -s tests -v` from the checkout. The tests
use local HTTP responses and temporary XDG directories. No gateway is required.
Pull requests build one package and exercise installation, service startup,
file output and removal on both Ubuntu releases.

The **Publish OctoECon** workflow runs manually from `main`. It uses the
`vdm-packages` environment, the `VDM_PACKAGES_USER` variable and the
`VDM_PACKAGES_TOKEN` secret. The optional `VDM_PACKAGES_URL` variable changes
the registry origin. Publication tests the package, uploads the same artifact
to both suites, verifies signed APT downloads and then creates the GitHub
release for the version in `VERSION`.
