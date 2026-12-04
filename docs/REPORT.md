# Technical and data report

## Summary

Activity Detector is a local Windows desktop application that records user-input patterns for human review. Its output is a description of observed input, not a determination of employee behavior. It does not estimate an employee's productivity or intent. Its current production detection logic is deterministic: the Random Forest described below is not loaded by `app.py` and does not generate alerts.

## Architecture and workflow

1. A person starts monitoring in the visible application.
2. `pynput` listeners receive keyboard and mouse events. On Windows, the event filter preserves signed fractional wheel deltas.
3. `ActivityCapture` retains a bounded, rolling 30-second sample. Pointer positions are sampled at most 20 times a second. Key identities and coordinates are used temporarily to calculate patterns.
4. `analyze` evaluates the rules below; a separate observation can be recorded when scrolling is received.
5. The desktop app saves event type, time, description and review state in SQLite. It shows local time and exports UTC timestamps as CSV.
6. The user can pause collection, inspect history, adjust two thresholds, mark entries reviewed and export records.

## Rules and thresholds

The default minimum duration is 3 seconds; the user can configure it between 3 and 30 seconds. Keyboard, click and scroll patterns require 12 events; mouse movement requires 30 sampled positions.

| Pattern | Rule |
| --- | --- |
| Repeated keys | At least 80% of adjacent key events are the same key. |
| Regular clicking / scrolling | The standard deviation of event gaps divided by their mean is at most 0.35. |
| Back-and-forth scrolling | At least 3 direction reversals on either axis, configurable from 3 to 20. Vertical and horizontal changes are counted separately. |
| Repeated mouse movement | At least 8 reversals on one axis, within a narrow path or small region. |

Scroll input also creates an `Activity` observation, separately from a `Pattern` record. Events are deduplicated while an episode stays in the rolling window. These values are engineering heuristics, not scientifically validated thresholds. Different devices, drivers, workloads and accessibility software can cause false positives and missed detections.

## Data collected by the app

**In memory:** event timestamps, key identity for repeat comparison, click/scroll events, and sampled pointer positions. The buffer is bounded and covers approximately 30 seconds; it is cleared when monitoring stops.

**On disk:** UTC event time, type, description and review status in `data/activity.sqlite3`, plus the user's settings. Raw typed content, key identity, pointer coordinates, window names and screenshots are not stored. The program does not perform screen capture, network upload, Muse integration, Google Sheets integration or fleet management. Exported CSV files contain the stored history and must be handled as potentially sensitive.

## Research data and models used during development

- **[Balabit Mouse Dynamics Challenge](https://github.com/balabit/Mouse-Dynamics-Challenge)**: the experimental research model used 1,000 windows from the dataset's training files as examples of genuine mouse activity. Balabit is a behavioral-authentication benchmark, not a labeled workplace fraud dataset. The repository describes simulated impostor labels as sessions from other genuine users, not automated activity. The dataset is not included in this repository; consult its source and applicable terms before use.
- **Generated samples:** `detector.py` generates ordinary and repetitive examples for a demonstration model. These represent programmed assumptions, not a representative population. The model was a scikit-learn Random Forest; 1,000 generated examples plus the Balabit windows were used for training and a further 200 generated examples were used for a synthetic holdout. A perfect score on those generated examples is not evidence of workplace performance or generalization.
- **Current app:** `app.py` invokes `analyze(None, ...)` and uses transparent rules. The experimental model file and real research dataset are deliberately not distributed in this repository. `detector.py` retains optional research/training code; its machine-learning dependencies are listed separately in `requirements-research.txt`.
- **Other reference projects:** Human vs Bot Typing and Mouse Tracking were inspected as research references; their source and weights are not incorporated.

## Evaluation

The supplied tests cover pattern rules, native scroll-delta decoding, history persistence, import rollback, settings validation and export. A synthetic GUI smoke check exercises a sample capture, database, UI history, pause/resume and export. Previous development checks included a real Windows listener test and a browser touchpad recording. These checks do not measure accuracy, fairness or robustness across workplaces, assistive technologies, unseen devices or applications. No independently labeled field dataset, confusion matrix or real-world false-positive rate is available.

## Operational boundaries

Monitoring is visibly controlled by the user. The software is not an employment decision system and must not be used as the sole basis for discipline or automated decisions. Applicable notice, workplace policy, retention, access control and local legal requirements are deployment responsibilities. History and exports should be access-controlled and retained only as needed. No independent security assessment has been completed.

## Dependencies and licensing

Python, Tkinter, SQLite and `pynput` power the app. `pynput` is LGPL-3.0; its rights and notices apply independently of this repository's MIT license. Optional model training also uses scikit-learn and joblib. Third-party datasets and repositories retain their own terms.
