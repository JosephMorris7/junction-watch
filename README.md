<div align="center">

<img src="docs/logo.svg" alt="Junction Watch logo" width="160">

# Junction Watch

**Traffic and pedestrian safety analysis from recorded CCTV**

Add a junction recording. See the traffic rebuilt in 3D, what the signal should do next, and the steps to do it.

[**Download for Windows**](https://github.com/JosephMorris7/junction-watch/releases/latest/download/junction-watch-windows.zip) · [Quick start](#quick-start) · [How it decides](#how-it-decides) · [Releases](https://github.com/JosephMorris7/junction-watch/releases) · [Report a problem](https://github.com/JosephMorris7/junction-watch/issues/new)

[![tests](https://github.com/JosephMorris7/junction-watch/actions/workflows/tests.yml/badge.svg)](https://github.com/JosephMorris7/junction-watch/actions/workflows/tests.yml)
![license](https://img.shields.io/badge/license-AGPL--3.0-5b9dff)
![python](https://img.shields.io/badge/python-3.13-3776ab?logo=python&logoColor=white)
![backend](https://img.shields.io/badge/backend-FastAPI-009688?logo=fastapi&logoColor=white)
![detection](https://img.shields.io/badge/detection-YOLO11-0b2a6f)
![tracking](https://img.shields.io/badge/tracking-ByteTrack-6f42c1)
![frontend](https://img.shields.io/badge/frontend-React%20%2B%20TypeScript-149eca?logo=react&logoColor=white)
![3D](https://img.shields.io/badge/3D-three.js-000000?logo=threedotjs&logoColor=white)

</div>

> **A personal learning project.** Junction Watch is a non-commercial, open-source project I built to practise
> computer vision and full-stack development, around a question: what could help traffic police at a busy
> junction in a city like Visakhapatnam? It analyses **recorded video only**, it **does not read or control
> real traffic signals**, and it is not affiliated with or endorsed by any police department or traffic authority.

![Live view: the suggested signal, its steps, the junction in 3D and the camera video](docs/images/live.jpg)

## What it does

| Feature | Details |
|---|---|
| **Detects and tracks** | Cars, motorcycles, buses, trucks, bicycles and people, with a tracking ID for each |
| **Measures each road** | Vehicles seen, vehicles waiting, waiting time, how busy it is |
| **Watches pedestrians** | Waiting, crossing, outside crossings, blocked crossings and possible near misses |
| **Decides** | Stop all vehicles, let people cross, or release a road, with the reason |
| **Guides** | Numbered steps to follow, the release order of the roads and the full analysis behind it |
| **Simulates control** | Red, amber and green buttons with safety rules enforced by the server |
| **Ambulance priority** | Reported by the officer, or suggested when a vehicle looks like an ambulance |
| **Shows it in 3D** | The junction and its traffic, rebuilt from a single camera |
| **Reports** | A short summary, PDF download and CSV files |

Everything runs on your own computer, on the CPU. Videos are not uploaded to any outside service.

## How it works

```mermaid
flowchart LR
    A[Recorded CCTV video] --> B[YOLO11n detection]
    B --> C[ByteTrack tracking]
    C --> D[Queues, waiting and pedestrian safety]
    D --> E[Rule-based signal engine]
    E --> F[Steps and release order]
    D --> G[3D view, alerts and reports]
    F --> H[Officer dashboard]
    G --> H
    H -->|simulated commands| I[Signal controller with safety rules]
    I --> H
```

1. **Add a video** (MP4, AVI or MOV). Nothing else is required.
2. The app recognises a camera it knows, or estimates up to four roads from how vehicles move.
3. It tracks every vehicle and person and measures each road through the whole clip.
4. A rule-based engine decides what the signal should do at each moment.
5. You watch the **Live view**, follow the steps, and open the **Report**.

## Screenshots

| In control: the step to carry out has its own button | Full analysis: every check and the release order |
|---|---|
| ![Officer control](docs/images/control.jpg) | ![Full analysis](docs/images/analysis.jpg) |
| **Ambulance priority** | **Report with PDF download** |
| ![Ambulance priority](docs/images/ambulance.jpg) | ![Report](docs/images/report.jpg) |

<sub>Screenshots show the Sherbrooke/Amherst junction in Montreal, from the Urban Tracker dataset
(see [credits](#licence-and-credits)). The video itself is not included in this repository.</sub>

## Quick start

### Windows
1. Install **Python 3.13 (64-bit)**: `winget install Python.Python.3.13`
2. [Download the zip](https://github.com/JosephMorris7/junction-watch/releases/latest/download/junction-watch-windows.zip) and extract it.
3. Open the `junction-watch` folder and double-click **start.bat**.
4. The first start installs packages and downloads the ambulance model (about 303 MB, once). It takes several
   minutes. If only that download fails, the app still runs and the next start tries again.
5. Choose a password, open <http://127.0.0.1:8000> and log in as `officer`.

### macOS (Apple Silicon) or Linux
```bash
git clone https://github.com/JosephMorris7/junction-watch.git
cd junction-watch
./start.sh
```

The dashboard is already built, so Node.js is not needed to run the app. Press **Ctrl+C** to stop it.

### A video to try
Use at least a minute from a **fixed** camera that looks along the roads. The
[Urban Tracker dataset](https://urbantracker.jpjodoin.com/dataset.html) has junction recordings used in research;
read its terms before using them. Straight top-down drone views and moving cameras give poor results.

## Using it

- **Live view** shows the junction in 3D, moving in step with the video. The card on the left says what to do
  now and lists the steps. Beside the 3D view are the camera video, each road with GO or STOP, the number
  waiting, its place in the release order, people, and moments to check.
- **Full analysis** opens the checks, the release order with reasons, and the safety rules.
- **Take control** lets you drive the simulated signal. Follow the highlighted step or use any button.
- **More details** holds the original video, the timeline, the signal log and Agree or Disagree.
- **Report** has a short summary, what to do, each road and people, with PDF and CSV downloads.

## How it decides

Checks are made in this order, and the screen shows which one settled the decision.

| | Check | Result |
|---|---|---|
| 1 | Is an ambulance coming? (reported by the officer) | Clear its road, without cutting short anyone crossing |
| 2 | Is anyone on a crossing, or on the road where no crossings are marked? | **Stop all vehicles** |
| 3 | Do people need to cross now? (past the waiting limit, or demand at least equal to the busiest road) | **Let people cross** |
| 4 | Has a road waited too long for green? | Release that road |
| 5 | Which road needs it most? | Release the road with the highest demand |

Road demand is a transparent score, not a trained model:

```text
demand = vehicles waiting + longest wait / 15 + 5 × road fill + 0.3 × vehicles on the road
green  = 4 s + (largest queue × 2 s), kept between the minimum and maximum green
```

Green is shortened if people are waiting to cross. Where no waiting area is marked, pedestrian demand is shown
as **unknown** rather than guessed. The rules are in [`server/signals.py`](server/signals.py) and the steps in
[`server/guide.py`](server/guide.py). Timings shown are the defaults and can be changed in the junction setup.

## Signal control (simulation)

**This does not change real traffic lights.** The buttons drive a simulated signal kept by the server.

| Button | What happens |
|---|---|
| **Take control** | The suggestion stops driving the lights; you do. |
| **Stop all vehicles** | The green road goes amber (after at least 3 s of green), then every road is red. |
| **Give green** | The other road goes amber, all roads pause on red, then your road turns green. |
| **Let people cross** | Every vehicle is stopped, then the walk signal and the time to finish crossing run in full. |
| **Hand back** | Ends with every road red, then the suggestion takes over again. |

The server enforces these rules whatever the screen asks for ([`server/controller.py`](server/controller.py)):

- Only a configured signal phase can be green, so conflicting roads are never green together.
- Every green ends with amber and an all-red pause.
- Changing road, letting people cross or handing back waits for the minimum green. A green never passes the maximum.
- No green starts while people are seen in the way, and a running green ends. Detection can miss people.
- Every command, refusal and automatic early end is logged.
- If the server stops answering, the signal state is shown as **unknown**.

Use one browser tab for control: two tabs at different moments of the video would disagree about who is crossing.
Restarting the app returns every video to suggestion mode.

## Ambulance priority (simulation)

Press **Ambulance coming** and pick its road. The app can also suggest it: when a vehicle looks like an ambulance,
its picture appears with **Give priority**, **Another road** and **Not an ambulance**. **The app never changes a
signal by itself.**

During priority:

- Another road's green ends after 3 s at the earliest, then amber and the all-red pause run in full.
- Walking time is never cut short, and no green starts while people are seen in the way.
- Other greens and the walk request are refused. **Stop all vehicles** cancels the priority.
- The green still has the configured maximum. If it runs out, priority ends and must be asked for again.

Spotting compares each large enough car, bus or truck with short descriptions using a general image model
(CLIP ViT-B/32 DataComp, run locally). It does not read sirens or flashing lights and cannot tell whether an
ambulance is on a call.

## The 3D view

| Do this | To |
|---|---|
| Drag, scroll, right-drag | Turn, zoom, move |
| **Overview**, **From above**, **Camera angle** or a road name | Jump to a viewpoint |
| **Camera picture on ground** | Lay the road picture under the vehicles (tall things look stretched) |
| Click a vehicle or person | See what it is and how long it has waited |

It is **rebuilt from one camera, not surveyed**. Camera height and horizon are estimated from the size of vehicles
and people, and the lens angle is assumed, so positions are approximate. Anything the camera could not see is
missing. No measurement or decision uses these 3D positions. A browser with WebGL is needed.

## How the roads are set up

| The video | What happens | What is measured |
|---|---|---|
| A camera the system knows | Its saved layout is used. One sample camera is included, **marked by hand in advance**. | Everything that layout supports |
| A new camera with enough moving traffic | Up to four roads are **estimated** from vehicle movement | Counts, queues, waiting, decisions. No crossings, stop lines or pedestrian waiting time |
| Too little movement | Counting only | Vehicles and people |

Estimated roads can be wrong, split or merged, so check them against the video. To correct them, open **Report**,
**Full details**, then **Adjust zones**, and draw crossings, waiting zones, stop lines or calibration once.

## Testing so far

| What was checked | Result |
|---|---|
| Automated tests for signal rules, ambulance priority, the step guide, geometry and risk logic | 78 pass |
| Browser checks of the whole app, run during development (not included here) | Pass on the sample clips |
| Ambulance spotting on 23 clear photos of British ambulances | All recognised |
| Ambulance spotting on 314 vehicle cut-outs from two clips with no ambulance | None flagged |
| Processing a 2 min 13 s, 800×600 clip on a 2-core test machine | About 70 s, plus conversion |

These are small checks, not an accuracy study. **Counting accuracy has not been measured.**

## Known limitations

- **No auto-rickshaw class** in the stock model.
- **Straight top-down views are poor**: in a test clip the stock model missed almost every car.
- **A moving camera is not detected**, and gives wrong roads and false alerts.
- Detailed testing used one real junction (Montreal). Not tested on a four-way view, Indian traffic,
  Indian ambulances, night or rain.
- Turn and time-to-collision logic are verified with simulated movements only.
- Tracking ID changes can inflate counts and shorten waits. Signs, parked or hidden objects cause errors.
- The suggested plan is open loop: recorded traffic does not react to it.
- Real-world speed and distance are not claimed without camera calibration.
- One shared login, one analysis at a time, SQLite storage.
- The original preview is unblurred. Processed video blurs heads approximately, not number plates.
- Controlling real signals would need the authority's approval, a controller integration and a hardware
  conflict monitor. None of that is part of this project.

## Project structure

```text
junction-watch/
├── server/              Python back end
│   ├── main.py          API, login and processing queue
│   ├── detector.py      YOLO detection and tracking
│   ├── analysis.py      Queues, waiting and pedestrian measurements
│   ├── risk.py          Safety events
│   ├── signals.py       Decision rules
│   ├── guide.py         Checks, release order and steps
│   ├── controller.py    Simulated signal with safety rules
│   ├── ambulance.py     Possible ambulance spotting
│   ├── autozones.py     Road estimation for new cameras
│   ├── ground.py        3D positions
│   └── reports.py       PDF and CSV
├── web/src/             React and TypeScript dashboard (three/ is the 3D view)
├── web/dist/            Built dashboard, ready to serve
├── tests/               Automated tests
├── models/              Detection model and ambulance text data
└── Dockerfile           Server deployment
```

## Configuration

| Variable | Purpose | Default |
|---|---|---|
| `APP_PASSWORD` | Dashboard password | required |
| `APP_USER` | User name | `officer` |
| `DATA_DIR` | Where videos and results are stored | `data` |
| `MAX_UPLOAD_MB` | Largest upload | `1024` |
| `MODEL_PATH` | Detection model | `models/yolo11n.pt` |
| `VEHICLE_MODEL_PATH` | Optional separate vehicle model | not set |
| `AMBULANCE_MODEL_PATH` | Ambulance spotting model | `models/clip_b32_datacomp.ts` |
| `ALLOW_NO_AUTH` | Set to `1` to skip login, for local testing only | not set |

**Indian vehicle classes (optional, untested):** point `VEHICLE_MODEL_PATH` at an Ultralytics-compatible model,
for example one from IISc's [UVH-26 release](https://huggingface.co/iisc-aim/UVH-26). Names such as
"Three-wheeler" are mapped. It is slower, and you must check that model's licence.

## Deploy on one AWS EC2 server

This Docker build **has not been tested yet**. Use Ubuntu 24.04 x86, `c7i-flex.large` or larger, 30 GB disk,
and open ports 22 and 8000 to **My IP** only. On the server:

```bash
sudo apt update && sudo apt install -y docker.io git
git clone https://github.com/JosephMorris7/junction-watch.git
cd junction-watch
sudo docker build -t junction-watch .
read -s -p "Choose a password: " PW; echo
sudo docker run -d --name junction --restart unless-stopped -p 8000:8000 \
  -e APP_PASSWORD="$PW" -v junction-data:/app/data junction-watch
```

Open `http://SERVER_IP:8000`. Plain HTTP is **not encrypted**: use test footage only, and add HTTPS before wider
access. Stop the instance when idle (disk is still billed).

## Development

```bash
python -m unittest discover -s tests -t .
cd web && npm ci && npm run build
```

For live dashboard changes, run the server on port 8000 and `npm run dev` inside `web`.

## Roadmap

- [ ] Measure counting accuracy against hand counts
- [ ] Compare these decisions with a fixed timer in a traffic simulation
- [ ] Warn when the camera is moving
- [ ] Detect auto-rickshaws
- [ ] Filter alerts by road, risk, type and time
- [ ] Test the AWS deployment

## Licence and credits

Copyright © 2026 Joseph Morris. Released under the [GNU AGPL-3.0](LICENSE).

| Used here | Licence |
|---|---|
| [Ultralytics YOLO](https://github.com/ultralytics/ultralytics) and the YOLO11n weights | AGPL-3.0 |
| [three.js](https://threejs.org), [React](https://react.dev), [Recharts](https://recharts.org) | MIT |
| [Manrope](https://github.com/sharanda/manrope) font | SIL Open Font License 1.1 |
| CLIP ViT-B/32 DataComp (downloaded on first start, not stored here) | See its publisher's terms |

Screenshot footage: J.-P. Jodoin, G.-A. Bilodeau, N. Saunier, *Urban Tracker: Multiple Object Tracking in Urban
Mixed Traffic*, IEEE Winter Conference on Applications of Computer Vision, 2014. Video provided by Marilyne
Brosseau, Jean-Simon Bourdeau and Nicolas Saunier.
