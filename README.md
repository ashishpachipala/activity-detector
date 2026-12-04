# Activity Detector

**A transparent, local Windows application for exploring repetitive computer-input patterns.**

Activity Detector observes keyboard, mouse and wheel events, displays live counters and records selected patterns for review. It is designed as a research and diagnostic tool: **an alert does not establish dishonesty, absence or productivity.** Normal work and assistive technologies can produce repetitive inputs.

![Windows](https://img.shields.io/badge/platform-Windows-0078D4) ![Python](https://img.shields.io/badge/Python-3.11-blue) ![License](https://img.shields.io/badge/license-MIT-green) ![Status](https://img.shields.io/badge/status-research%20%2F%20local-orange)

## At a glance

- **Live activity:** counts of key events, clicks, scrolling and sampled mouse movement.
- **Patterns:** repeated keys, regular clicks or scrolling, back-and-forth scrolling and narrow repeated mouse paths.
- **Local history:** searchable records, review markers and CSV export.
- **Controls:** visible start and pause buttons, configurable pattern duration and scroll reversals.
- **Privacy:** typed text, screen contents, coordinates and application titles are not saved; monitoring runs only while enabled.

> Touchpad support varies by application. Some applications consume touchpad gestures without emitting the wheel events observed by this tool. A zero count does not prove inactivity.

## How it works

```mermaid
flowchart LR
 A[Windows input events] --> B[30-second in-memory window]
 B --> C[Explicit pattern rules]
 C --> D[Local SQLite history]
 D --> E[Review and CSV export]
```

Input is sampled through `pynput`. A rule produces a descriptive pattern record; received scrolling can also be recorded as an ordinary **activity observation**. Data is not sent to a server. The app uses **rules, not machine learning, for alerts**. An earlier research model was trained experimentally but is not part of the deployed app. See the [technical and data report](docs/REPORT.md) for methods, sources, thresholds and limitations.

## Screenshots

Screenshots are captured from the application using fabricated sample events. They show interface behavior, not evidence of employee activity.

### Live activity

![Live dashboard showing fabricated scroll activity](screenshots/live.png)

### Searchable history

![History showing fabricated records](screenshots/history.png)

### Settings

![Settings and help screen](screenshots/settings.png)

## Get started

Windows with Python 3.11 is required for the source version. In PowerShell, from the project directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Click **Start monitoring**. Select **Pause monitoring** or close the window to stop collection. In **History**, search, mark records reviewed or export a CSV. The database is created in the `data/` folder beside `app.py`; keep it out of version control.

## Test

```powershell
.\.venv\Scripts\python.exe -m unittest discover -p "test_*.py" -v
.\.venv\Scripts\python.exe app.py --smoke-test smoke-result.txt
```

The smoke test uses synthetic events and temporary storage. `live_selfcheck.py` injects events into a temporary test window; run it only in an appropriate environment. Results from these tests do not establish field accuracy.

## Documentation

- [Detailed technical and data report](docs/REPORT.md)
- [Responsible use and privacy](docs/RESPONSIBLE-USE.md)
- [Contributing](CONTRIBUTING.md)

## License

Project source is offered under the [MIT License](LICENSE). Dependencies have their own licenses; `pynput` is LGPL-3.0. The Balabit dataset and research repositories described in the report are not bundled or relicensed.
