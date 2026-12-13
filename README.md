# Automated Trading Journal

Pulls closed trades from MetaTrader 5 and writes them to a Google Sheet automatically. Safe to run repeatedly: trades that were already recorded are skipped.

## Features

- Reads the last 7 days of deals from MT5 through the Python API
- Matches each position's opening and closing deals into one row per trade
- Detects Forex or Index from the symbol's path in your broker's list
- Keeps a `SyncLog` tab of recorded ticket numbers to prevent duplicates
- Copies formula columns from a template row, so new rows calculate automatically

## How it works

```mermaid
flowchart TD
    A([Run python journal.py]) --> B[Connect to MT5 terminal]
    B -->|Failed| X1([Stop: print error])
    B -->|OK| C[Open Google Sheet<br/>Trading Log and SyncLog tabs]
    C --> D[Load already-synced tickets<br/>from SyncLog]
    D --> E[Fetch deals from the last 7 days]
    E --> F[Keep BUY and SELL deals<br/>that have a symbol]
    F --> G[Group deals by position_id]
    G --> H{Has an IN deal<br/>and an OUT deal?}
    H -->|No| G
    H -->|Yes| I{Exit ticket already<br/>in SyncLog?}
    I -->|Yes| G
    I -->|No| J[Build one trade row<br/>entry, exit, SL, TP, lot, asset type]
    J --> K{Any new trades?}
    K -->|No| X2([Stop: nothing to record])
    K -->|Yes| L[Find next empty row<br/>by column A]
    L --> M[Copy formulas from template row 4]
    M --> N[Write input columns A–H and J–L<br/>and formula columns I, M, N, P–S]
    N --> O[Append tickets to SyncLog]
    O --> X3([Done])
```

## Project structure

```
journal.py        Records new MT5 trades to Google Sheets
diagnose.py       Prints raw deals from the last 18 hours to check matching
credentials.json  Google service account key (ignored by git)
.vscode/          VS Code settings (ignored by git)
```

## Requirements

- Windows with the MetaTrader 5 terminal installed, logged in to your account
- Python 3.10 or later
- Packages:

  ```bash
  pip install MetaTrader5 pandas gspread google-auth
  ```

- A Google Sheet with a `Trading Log` tab. Rows 1–3 are headers, and data starts at row 4.
- A Google Cloud service account with the Google Sheets API and Google Drive API enabled. Share the sheet with the service account's email as an editor.

## Configuration

Edit these constants at the top of `journal.py`:

| Constant | Meaning | Default |
|---|---|---|
| `SHEET_URL` | Link to your Google Sheet | — |
| `TAB_NAME` | Tab that receives trades | `Trading Log` |
| `CREDENTIALS_FILE` | Path to the service account key | `credentials.json` |
| `FORMULA_TEMPLATE_ROW` | Row that holds a complete set of formulas | `4` |
| `FIRST_DATA_ROW` | First row of real data | `4` |
| `RESET_AND_START_FROM_FIRST_ROW` | Clears existing data when `True` | `False` |

> **Warning:** Setting `RESET_AND_START_FROM_FIRST_ROW = True` clears columns A–H and J–L from `FIRST_DATA_ROW` downward and empties the `SyncLog` tab. Use it once, then set it back to `False`.

## Usage

1. Open MT5 and log in to the account you want to track.
2. Run:

   ```bash
   python journal.py
   ```

3. If there are new trades, the script writes them below the last filled row in column A and prints how many were recorded.

To check how deals are being matched, run `python diagnose.py`.

## Trade matching rules

- Only BUY and SELL deals with a symbol are used.
- Deals are grouped by `position_id`. The opening deal is `entry = IN`, and the closing deal is `entry = OUT` or `OUT_BY`.
- The `ticket` of the closing deal is the trade's ID. If it is already in `SyncLog`, the trade is skipped.
- SL and TP come from the orders attached to the same position.

## Limitations

- **Only 7 days are read.** If the script does not run within 7 days after a trade closes, that trade is never recorded. Run it at least once a week.
- **Forex vs Index is guessed from the symbol path.** If your broker groups symbols differently, change `get_asset_type`.
- **Partial closes are not handled.** The last closing deal is used as the exit price.
- **No scheduler.** The script runs only when you start it.
- Columns I, M, N, P, Q, R and S contain formulas. Do not type over them.

## Security

- Do not commit `credentials.json`. It is listed in `.gitignore`.
- If the key was ever shared or published, create a new key in Google Cloud Console and delete the old one.
- `SHEET_URL` is currently in the code. Before making the repo public, move it to an environment variable.
