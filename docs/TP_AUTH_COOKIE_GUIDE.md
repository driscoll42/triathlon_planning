# How to Get Your TrainingPeaks Auth Cookie (`Production_tpAuth`)

TrainingPeaks uses a session cookie named **`Production_tpAuth`** for its private web API. Because it expires periodically, you will need to refresh it in `config/trainingpeak.env` whenever a sync returns `HTTP 401 Unauthorized`.

---

## Step-by-Step Instructions

1. **Log in to TrainingPeaks**
   - Open [https://app.trainingpeaks.com](https://app.trainingpeaks.com) in your web browser (Chrome, Edge, or Firefox) and sign in normally.

2. **Open Browser Developer Tools**
   - Press **`F12`** (or **`Ctrl+Shift+I`** on Windows / **`Cmd+Option+I`** on macOS).

3. **Locate the `Production_tpAuth` Cookie**
   - **Chrome / Edge:** Go to the **Application** tab → expand **Cookies** in the left sidebar → click **`https://app.trainingpeaks.com`**.
   - **Firefox:** Go to the **Storage** tab → expand **Cookies** → click **`https://app.trainingpeaks.com`**.
   - Find the row named **`Production_tpAuth`** and copy its **Value** (double-click the Value cell and press `Ctrl+C` / `Cmd+C`).

4. **Save It to `config/trainingpeak.env`**
   - Open `config/trainingpeak.env` (gitignored — never commit this file).
   - Replace the value of `TP_AUTH_COOKIE`:
     ```env
     TP_AUTH_COOKIE="<paste_cookie_value_here>"
     ```
   - Keep `TP_LIBRARY_ID` as-is.

---

## Syncing a Week to Your TrainingPeaks Calendar

Once `TP_AUTH_COOKIE` is updated:

1. **Preview (dry-run, no API writes):**
   ```powershell
   python scripts/sync_plan_to_tp.py --week 1 --start-date 2026-11-23 --dry-run
   ```
2. **Push to TrainingPeaks Calendar** (live writes are disabled by default; opt in deliberately per run, `ADR-039`):
   ```powershell
   $env:TRIPLAN_TP_LIVE_WRITES = "1"
   python scripts/sync_plan_to_tp.py --week 1 --start-date 2026-11-23 --push
   Remove-Item Env:TRIPLAN_TP_LIVE_WRITES
   ```
   - `--start-date` must be a Monday.
   - Use `--plan training_plans/optimized_olympic_16w_daily.csv` to target a different generated plan (defaults to `training_plans/level0_hybrid_20w_daily.csv`).
   - Duplicate `(workoutDay, title)` entries are skipped automatically unless `--force` is passed (which updates planned entries in place; completed workouts are never overwritten).

### Garmin Watch Sync
If your TrainingPeaks account is linked to Garmin Connect (Calendar Sync enabled in TrainingPeaks **Settings → Apps & Devices**), scheduled Run/Bike/Swim workouts on your TrainingPeaks calendar will automatically sync to Garmin Connect and your watch.
