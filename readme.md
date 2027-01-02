
![Logo](https://raw.githubusercontent.com/JortvanSchijndel/FusionSolarPlus/refs/heads/master/branding/logo.png)

<table align="center" border="0">
  <tr>
    <td align="center">
      <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=JortvanSchijndel&repository=FusionSolarPlus&category=Integration">
        <img alt="Total Downloads" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fanalytics.home-assistant.io%2Fcustom_integrations.json&query=%24.fusionsolarplus.total&logo=homeassistantcommunitystore&logoColor=%235c5c5c&label=Total%20Downloads&labelColor=%23ffffff&color=%234983FF&cacheSeconds=600">
      </a>
    </td>
    <td align="center">
      <a href="https://github.com/JortvanSchijndel/FusionSolarPlus/releases">
        <img alt="GitHub Release" src="https://img.shields.io/github/v/release/JortvanSchijndel/FusionSolarPlus?display_name=release&logo=V&logoColor=%235c5c5c&label=Latest%20Version&labelColor=%23ffffff&color=%234983FF&cacheSeconds=600">
      </a>
    </td>
    <td align="center">
      <a href="https://github.com/JortvanSchijndel/FusionSolarPlus/actions/workflows/lint.yml">
        <img alt="Lint Workflow" src="https://img.shields.io/github/actions/workflow/status/JortvanSchijndel/FusionSolarPlus/lint.yml?logo=testcafe&logoColor=%235c5c5c&label=Lint%20Workflow&labelColor=%23ffffff&color=%234983FF&cacheSeconds=600">
      </a>
    </td>
    <td align="center">
      <a href="https://github.com/JortvanSchijndel/FusionSolarPlus/actions/workflows/validate.yml">
        <img alt="Hassfest & HACS Validation Workflow" src="https://img.shields.io/github/actions/workflow/status/JortvanSchijndel/FusionSolarPlus/validate.yml?logo=testcafe&logoColor=%235c5c5c&label=Hassfest%20%26%20HACS%20Validation%20Workflow&labelColor=%23ffffff&color=%234983FF&cacheSeconds=600">
      </a>
    </td>
  </tr>
</table>

___
# FusionSolarPlus
This integration brings full FusionSolar support to Home Assistant, with entities for plants, inverters, and more. It authenticates using your FusionSolar username and password or using a kiosk URL. I originally built it as a custom Python script that sent data via MQTT, but realizing others might want a Home Assistant integration with full entity support, I ported it with AI into a proper integration for easier use.

## Setup
Click the button below and download the FusionSolarPlus integration.

<a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=JortvanSchijndel&repository=FusionSolarPlus&category=Integration" target="_blank" rel="noreferrer noopener"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open your Home Assistant instance and open a repository inside the Home Assistant Community Store." /></a>

Once installed:

1. Click on **"Add Integration"** and search for **"FusionSolarPlus."**
2. Choose **Credentials** (username, password, and subdomain) or **Kiosk URL**.
3. Select your **Plant** — all devices in that plant are discovered and added automatically.
4. Choose between **Simple** (essential entities) or **Complex** (all entities), and optionally enable **Installer access** if you want to control devices or change configuration settings.

> [!WARNING]
> Some regional subdomains (such as `intl`, `la5`, and `jp5`) may not work currently due to regional login/endpoint differences.

# Energy Dashboard

FusionSolarPlus is fully compatible with the integrated Home Assistant energy dashboard. 

When configuring the energy dashboard you need to provide the following settings:

|                          | Energy dashboard setting         | Device Type  | Entity                           |
|--------------------------|----------------------------------|:------------:|----------------------------------|
| **Electricity Grid**     | Grid Consumption                 | Power Sensor | Negative Active Energy           |
|                          | Return to Grid                   | Power Sensor | Positive Active Energy           |
| **Home Battery Storage** | Energy going in to the battery   |   Battery    | Energy Charged Today             |
|                          | Energy coming out of the battery |   Battery    | Energy Discharged Today          |
|                          | Battery power                    | Plant        | Energy Flow Battery Power       |
| **Solar Panels**         | Solar Production                 |   Inverter   | Daily Energy (for each inverter) |

## Breaking change for Energy Flow Battery Power

The plant's **Energy Flow Battery Power** sensor now follows the
[Home Assistant battery power convention](https://www.home-assistant.io/docs/energy/battery/).
Charging at 4.1 kW reads **−4.1 kW**. Discharging at 4.1 kW reads **+4.1 kW**.

- Turn off **Invert** for this sensor in the Energy dashboard if you enabled it.
- Remove any sign reversal in templates or cards. Review automations that use positive power to detect charging.
- Check the direction during a known charging or discharging session.

If the energy balance is unavailable, the integration uses the battery's flow direction.
A nonzero reading with no clear direction is unknown. A measured zero stays zero.
Daily energy totals (kWh) and separate battery, module and pack sensors are unchanged.

# Entities

During setup (and later by clicking **Configure** on the integration entry), you can choose between two **Entity Modes**:
- **Simple**: Creates only the essential everyday monitoring and Energy Dashboard entities (hides optimizers, per-PV-string sensors, per-phase voltages/currents/powers, reactive power, power factor, battery module/pack details, and advanced EMMA settings).
- **Complex**: Creates **all** available entities for every supported device.

> **Note:** **Complex** includes every entity listed in **Simple**, plus the additional **Complex-only** entities below.

<!-- ENTITIES_START -->

<details>
<summary><b>Supported Entities by Device (Simple vs Complex)</b></summary>

### Plant
| Entity | Category | Mode | Unit |
| :--- | :---: | :---: | :---: |
| Real-time Power | Sensor | Simple | kW |
| Monthly Energy | Sensor | Simple | kWh |
| Total Energy | Sensor | Simple | kWh |
| Today Income | Sensor | Simple | — |
| Today Energy | Sensor | Simple | kWh |
| Yearly Energy | Sensor | Simple | kWh |
| Self Used Energy Today | Sensor | Simple | kWh |
| Consumption Today | Sensor | Simple | kWh |
| PV Self Consumption | Sensor | Simple | kWh |
| PV Feed-In Energy | Sensor | Simple | kWh |
| Imported Grid Energy | Sensor | Simple | kWh |
| Total Consumption | Sensor | Simple | kWh |
| Grid Import Ratio | Sensor | Complex | % |
| Self Consumption Ratio | Sensor | Complex | % |
| Self Consumption Ratio (by PV production) | Sensor | Complex | % |
| Flow Solar Power | Sensor | Simple | kW |
| Energy Flow Battery Power | Sensor | Simple | kW |
| Flow Load Power | Sensor | Simple | kW |
| Flow Grid Power | Sensor | Simple | kW |
| Daily Production Energy | Sensor | Complex | kWh |
| Daily Feed-In Ratio | Sensor | Complex | % |
| Daily Generator Energy | Sensor | Complex | kWh |
| Daily Business Generator Energy | Sensor | Complex | kWh |
| Daily Generator Energy Ratio | Sensor | Complex | % |
| Daily Business Generator Energy Ratio | Sensor | Complex | % |
| Previous Month Production Energy **! Previous Month Entities may not appear !**| Sensor | Complex | kWh |
| Previous Month Self Used Energy | Sensor | Complex | kWh |
| Previous Month Feed-In Energy | Sensor | Complex | kWh |
| Previous Month Imported Grid Energy | Sensor | Complex | kWh |
| Previous Month Consumption Energy | Sensor | Complex | kWh |
| Previous Month PV Self Consumption | Sensor | Complex | kWh |
| Previous Month Generator Energy | Sensor | Complex | kWh |
| Previous Month Business Generator Energy | Sensor | Complex | kWh |
| Previous Month Feed-In Ratio | Sensor | Complex | % |
| Previous Month Grid Import Ratio | Sensor | Complex | % |
| Previous Month Self Consumption Ratio | Sensor | Complex | % |
| Previous Month Self Consumption Ratio (by PV production) | Sensor | Complex | % |
| Previous Month Generator Energy Ratio | Sensor | Complex | % |
| Previous Month Business Generator Energy Ratio | Sensor | Complex | % |
| Current Month Production Energy | Sensor | Complex | kWh |
| Current Month Self Used Energy | Sensor | Complex | kWh |
| Current Month Feed-In Energy | Sensor | Complex | kWh |
| Current Month Imported Grid Energy | Sensor | Complex | kWh |
| Current Month Consumption Energy | Sensor | Complex | kWh |
| Current Month PV Self Consumption | Sensor | Complex | kWh |
| Current Month Generator Energy | Sensor | Complex | kWh |
| Current Month Business Generator Energy | Sensor | Complex | kWh |
| Current Month Feed-In Ratio | Sensor | Complex | % |
| Current Month Grid Import Ratio | Sensor | Complex | % |
| Current Month Self Consumption Ratio | Sensor | Complex | % |
| Current Month Self Consumption Ratio (by PV production) | Sensor | Complex | % |
| Current Month Generator Energy Ratio | Sensor | Complex | % |
| Current Month Business Generator Energy Ratio | Sensor | Complex | % |
| Yearly Production Energy | Sensor | Complex | kWh |
| Yearly Self Used Energy | Sensor | Complex | kWh |
| Yearly Feed-In Energy | Sensor | Complex | kWh |
| Yearly Imported Grid Energy | Sensor | Complex | kWh |
| Yearly Consumption Energy | Sensor | Complex | kWh |
| Yearly PV Self Consumption | Sensor | Complex | kWh |
| Yearly Generator Energy | Sensor | Complex | kWh |
| Yearly Business Generator Energy | Sensor | Complex | kWh |
| Yearly Feed-In Ratio | Sensor | Complex | % |
| Yearly Grid Import Ratio | Sensor | Complex | % |
| Yearly Self Consumption Ratio | Sensor | Complex | % |
| Yearly Self Consumption Ratio (by PV production) | Sensor | Complex | % |
| Yearly Generator Energy Ratio | Sensor | Complex | % |
| Yearly Business Generator Energy Ratio | Sensor | Complex | % |
| Lifetime Production Energy | Sensor | Complex | kWh |
| Lifetime Self Used Energy | Sensor | Complex | kWh |
| Lifetime Feed-In Energy | Sensor | Complex | kWh |
| Lifetime Imported Grid Energy | Sensor | Complex | kWh |
| Lifetime Consumption Energy | Sensor | Complex | kWh |
| Lifetime PV Self Consumption | Sensor | Complex | kWh |
| Lifetime Generator Energy | Sensor | Complex | kWh |
| Lifetime Business Generator Energy | Sensor | Complex | kWh |
| Lifetime Feed-In Ratio | Sensor | Complex | % |
| Lifetime Grid Import Ratio | Sensor | Complex | % |
| Lifetime Self Consumption Ratio | Sensor | Complex | % |
| Lifetime Self Consumption Ratio (by PV production) | Sensor | Complex | % |
| Lifetime Generator Energy Ratio | Sensor | Complex | % |
| Lifetime Business Generator Energy Ratio | Sensor | Complex | % |

### Inverter
| Entity | Category | Mode | Unit |
| :--- | :---: | :---: | :---: |
| Active power | Sensor | Simple | kW |
| Cumulative energy | Sensor | Simple | kWh |
| Daily energy | Sensor | Simple | kWh |
| Grid frequency | Sensor | Complex | Hz |
| Grid phase A current | Sensor | Complex | A |
| Grid phase B current | Sensor | Complex | A |
| Grid phase C current | Sensor | Complex | A |
| Grid voltage | Sensor | Complex | V |
| Insulation resistance | Diagnostic | Complex | MΩ |
| Internal temperature | Sensor | Simple | °C |
| Inverter efficiency | Sensor | Simple | % |
| Inverter rated power | Diagnostic | Complex | kW |
| Inverter startup time | Diagnostic | Simple | — |
| Inverter shutdown time | Diagnostic | Simple | — |
| Inverter status | Sensor | Simple | — |
| Output mode | Sensor | Complex | — |
| Output reactive power | Sensor | Complex | kvar |
| Phase A voltage | Sensor | Complex | V |
| Phase B voltage | Sensor | Complex | V |
| Phase C voltage | Sensor | Complex | V |
| Power factor | Sensor | Complex | — |
| [PV {n}] Input Power | Sensor | Complex | W |
| [PV {n}] Input Voltage | Sensor | Complex | V |
| [PV {n}] Input Current | Sensor | Complex | A |
| [Optimizer {n}] Output Power | Sensor | Complex | W |
| [Optimizer {n}] Total Energy | Sensor | Complex | kWh |
| [Optimizer {n}] Input Voltage | Sensor | Complex | V |
| [Optimizer {n}] Running Status | Sensor | Complex | — |
| [Optimizer {n}] Temperature | Sensor | Complex | °C |
| [Optimizer {n}] Input Current | Sensor | Complex | A |
| [Optimizer {n}] Output Voltage | Sensor | Complex | V |
| [Optimizer {n}] Output Current | Sensor | Complex | A |

### Power Sensor
| Entity | Category | Mode | Unit |
| :--- | :---: | :---: | :---: |
| Meter Status | Sensor | Simple | — |
| Positive Active Energy | Sensor | Simple | kWh |
| Negative Active Energy | Sensor | Simple | kWh |
| Reactive Power | Sensor | Complex | var |
| Active Power | Sensor | Simple | W |
| Power Factor | Sensor | Complex | — |
| Phase A Active Power | Sensor | Complex | W |
| Phase B Active Power | Sensor | Complex | W |
| Phase C Active Power | Sensor | Complex | W |
| Phase A Voltage | Sensor | Complex | V |
| Phase B Voltage | Sensor | Complex | V |
| Phase C Voltage | Sensor | Complex | V |
| Phase A Current | Sensor | Complex | A |
| Phase B Current | Sensor | Complex | A |
| Phase C Current | Sensor | Complex | A |
| Grid Frequency | Sensor | Complex | Hz |
| Communication Status | Diagnostic | Complex | — |
| AB Line Voltage | Sensor | Complex | V |
| BC Line Voltage | Sensor | Complex | V |
| CA Line Voltage | Sensor | Complex | V |
| Active Power (DTSU) | Sensor | Simple | kW |
| Reactive Power (DTSU) | Sensor | Complex | kVar |
| Phase A Active Power (DTSU) | Sensor | Complex | kW |
| Phase B Active Power (DTSU) | Sensor | Complex | kW |
| Phase C Active Power (DTSU) | Sensor | Complex | kW |
| iAcMeter Status | Diagnostic | Complex | — |
| iAcMeter IP Address | Diagnostic | Complex | — |
| DTSU Communication Status | Diagnostic | Complex | — |
| iAcMeter Mode | Diagnostic | Complex | — |
| Meter Data Source | Diagnostic | Complex | — |

### Battery
| Entity | Category | Mode | Unit |
| :--- | :---: | :---: | :---: |
| Running Status | Sensor | Simple | — |
| Charge/Discharge Power | Sensor | Simple | W |
| Bus Voltage | Sensor | Complex | V |
| SOC | Sensor | Simple | % |
| Total Charge Energy | Sensor | Simple | kWh |
| Total Discharge Energy | Sensor | Simple | kWh |
| Daily Charge Energy | Sensor | Simple | kWh |
| Daily Discharge Energy | Sensor | Simple | kWh |
| Charge/Discharge Mode | Sensor | Simple | — |
| Backup Time | Sensor | Complex | min |
| Battery Health Check | Diagnostic | Complex | — |
| Battery Temperature | Sensor | Simple | °C |
 | Rated Capacity|Sensor|Simple|kWh|
| [Module {n} - BP {bp}] Voltage | Sensor | Complex | V |
| [Module {n} - BP {bp}] SOC | Sensor | Complex | % |
| [Module {n} - BP {bp}] Charge/Discharge Power | Sensor | Complex | kW |
| [Module {n} - BP {bp}] Maximum Temperature | Sensor | Complex | °C |
| [Module {n} - BP {bp}] Minimum Temperature | Sensor | Complex | °C |
| [Module {n} - BP {bp}] Total Discharge Energy | Sensor | Complex | kWh |
| [Module {n} - BP {bp}] Operating Status | Sensor | Complex | — |
| [Module {n} - BP {bp}] Battery Health Check | Diagnostic | Complex | — |
| [Module {n} - BP {bp}] Heating Status | Sensor | Complex | — |
| [Module {n}] Battery Pack SOC Spread | Diagnostic | Complex | pp |
| [Module {n}] Battery Pack Voltage Spread | Diagnostic | Complex | V |
| [Module {n}] Battery Pack Temperature Spread | Diagnostic | Complex | °C |
| [Module {n}] SOC | Sensor | Complex | % |
| [Module {n}] Charge/Discharge Power | Sensor | Complex | kW |
| [Module {n}] Internal Temperature | Sensor | Complex | °C |
| [Module {n}] Daily Charge Energy | Sensor | Complex | kWh |
| [Module {n}] Daily Discharge Energy | Sensor | Complex | kWh |
| [Module {n}] Total Discharge Energy | Sensor | Complex | kWh |
| [Module {n}] Total Charge Energy | Sensor | Complex | kWh |
| [Module {n}] Bus Voltage | Sensor | Complex | V |
| [Module {n}] Bus Current | Sensor | Complex | A |
| [Module {n}] Working Status | Sensor | Complex | — |
| [Module {n}] FE Connection | Diagnostic | Complex | — |

Pack spreads compare installed packs within a module. SOC spread is measured in percentage points (pp).
Temperature spread runs from the lowest pack minimum to the highest pack maximum.
Each spread requires at least two packs and matching measurement timestamps for that metric.

### EMMA
| Entity | Category | Mode | Unit |
| :--- | :---: | :---: | :---: |
| Forward Active Energy | Sensor | Simple | kWh |
| Reverse Active Energy | Sensor | Simple | kWh |
| Reactive Power | Sensor | Complex | kvar |
| Active Power | Sensor | Simple | kW |
| Power Factor | Sensor | Complex | — |
| Active Power Pa | Sensor | Complex | kW |
| Active Power Pb | Sensor | Complex | kW |
| Active Power Pc | Sensor | Complex | kW |
| Phase A Voltage | Sensor | Complex | V |
| Phase B Voltage | Sensor | Complex | V |
| Phase C Voltage | Sensor | Complex | V |
| Phase A Current | Sensor | Complex | A |
| Phase B Current | Sensor | Complex | A |
| Phase C Current | Sensor | Complex | A |
| Peak Shaving | Sensor | Complex | — |
| Backup Power SOC for Peak Shaving | Sensor | Complex | % |
| Peak Power | Sensor | Complex | kW |
| Allowed AC Charge Power | Sensor | Complex | kW |
| Working Mode | Sensor | Simple | — |
| Charge from AC | Sensor | Complex | — |
| Grid Charge Cutoff SOC | Sensor | Complex | % |
| Active Power Control Mode | Sensor | Complex | — |
| Max Grid Feed-in Power | Sensor | Complex | kW |
| Maximum Mains Power | Sensor | Complex | kW |
| PV Power Priority | Sensor | Complex | — |

### Backup Box
| Entity | Category | Mode | Unit |
| :--- | :---: | :---: | :---: |
| Status | Sensor | Simple | — |
| Grid A Phase Voltage | Sensor | Complex | V |
| Grid B Phase Voltage | Sensor | Complex | V |
| Grid C Phase Voltage | Sensor | Complex | V |
| Phase A Voltage of Backup Load | Sensor | Complex | V |
| Phase B Voltage of Backup Load | Sensor | Complex | V |
| Phase C Voltage of Backup Load | Sensor | Complex | V |
| Internal Ambient Temperature | Diagnostic | Simple | °C |

### Car Charger

#### Read a day of charging history

In **Developer Tools → Actions**, choose **FusionSolarPlus: Get charger history**,
select a single-connector charger and choose a date. Use a portal account and
set Home Assistant to the same time zone as the plant. In an automation, save
the action response in a variable:

```yaml
- action: fusionsolarplus.get_charger_history
  data:
    device_id: "REPLACE_WITH_HOME_ASSISTANT_DEVICE_ID"
    date: "2026-01-15"
  response_variable: charging
```

The response contains the requested `date` and two lists of readings. Each
reading has a `start` timestamp with UTC offset and a numeric `value`.

| List | What the value means | Observed interval |
| --- | --- | --- |
| `charging.total_energy_kwh` | Lifetime energy delivered by the connector | Hourly |
| `charging.output_power_kw` | Output power, including zero when idle | Five minutes |

The portal can label an hour with its start time even when the counter
already includes charging during that hour. Keep this in mind when comparing
readings with session start and stop times. Missing samples are omitted.
An empty list means no valid readings were returned for that series.

This action makes two requests on demand using the existing session. It does
not change live sensors or write statistics to Recorder. Availability and
sampling intervals can vary by device and account.

#### Control the wallbox

Wallbox control is **off by default**, because it uses an unofficial Huawei interface.
Enable it under **Settings → Devices & Services → FusionSolarPlus → Configure**. Without
it, only the sensors are available.

Single-connector Wallboxes can be controlled without installer access. Sign in with
the plant owner's account, as other accounts may lack the permission for some controls.
Only tested with a SCharger-22KT-S0 and an EMMA-A02 so far.

| Entity | What it does |
| --- | --- |
| Charging | Starts or stops charging. Also on while waiting for PV power or a window |
| PV Surplus Charging | On: PV surplus, off: normal charging |
| Next Ride Departure, Next Ride Energy Target, Set Next Ride | Charge a given energy before the next departure. Turning Charging off cancels the ride |
| Scheduled Charging | On: charge in the saved windows, off: normal charging |
| Charging Window *n* Active | Uses or skips a saved window. Repeating windows are numbered first |
| New Charging Window ..., Add Charging Window | Creates a window. Without a weekday it is used once |
| Charging Window to Delete, Delete Charging Window | Deletes a window |
| Cable Lock, Dynamic Charging Power | Settings of the wallbox |

To use the saved windows, turn on **Scheduled Charging** and then **Charging**. The
mode and the windows can only be changed while **Charging** is off.

The same is available as the actions `fusionsolarplus.set_next_ride`,
`fusionsolarplus.add_charging_window` and `fusionsolarplus.delete_charging_window`.

Every command is read back and fails with an error if the wallbox does not confirm it.
The portal replaces all windows on each change, so the previous list is saved in
`.storage/fusionsolarplus_plan_backup` first. Repeating windows are stored in UTC and
may shift by an hour when the clocks change. Windows for certain weekdays cannot start
right after midnight. Charging power limits stay read-only, because lowering them can
delete saved windows.

#### Live sensors

In Complex mode, single-connector Wallboxes can report read-only charging settings.
The integration requests these settings at most every five minutes for an unchanged
device pair. Availability depends on firmware and account permissions. Configured
limits can differ from actual charging power. Automatic Phase Switching reports
whether switching is enabled, not the number of phases in use.

| Entity | Category | Mode | Unit |
| :--- | :---: | :---: | :---: |
| Dynamic Charging Power Limit | Diagnostic | Complex | kW |
| Fixed Maximum Charging Power | Diagnostic | Complex | kW |
| Configured Working Mode | Diagnostic | Complex | — |
| Maximum Charge Current | Diagnostic | Complex | A |
| Automatic Phase Switching | Diagnostic | Complex | — |
| Connector Locking Mode | Diagnostic | Complex | — |
| Maximum Grid Power in PV Mode | Diagnostic | Complex | kW |
| PV Surplus Start Threshold | Diagnostic | Complex | kW |
| Dynamic Charging Power Enabled | Diagnostic | Complex | — |
| Connector Type | Diagnostic | Complex | — |
| Rated Output Power | Diagnostic | Complex | kW |
| Status | Sensor | Simple | — |
| Relay Status | Diagnostic | Complex | — |
| Connector Temperature | Sensor | Complex | °C |
|Connector Number | Diagnostic | Complex | - |
| Port Count | Diagnostic | Complex | - |
| Phase A Current | Sensor | Complex | A |
| Phase B Current | Sensor | Complex | A |
| Phase C Current | Sensor | Complex | A |
| Output Power | Sensor | Simple | kW |
| PWM Duty | Sensor | Complex | % |
| Connector Lock | Diagnostic | Complex | — |
| Working Mode | Sensor | Complex | — |
| Departure Time | Sensor | Complex | — |
| Planned Charge Energy | Sensor | Complex | kWh |
| Connection Status | Diagnostic | Simple | — |
| Charging Duration | Sensor | Simple | s |
| Energy Charged | Sensor | Simple | kWh |
| Hardware Version | Diagnostic | Complex | — |
| Rated Power | Diagnostic | Complex | kW |
| Phase A Voltage | Sensor | Complex | V |
| Phase B Voltage | Sensor | Complex | V |
| Phase C Voltage | Sensor | Complex | V |
| Total Energy | Sensor | Simple | kWh |
| Charger Temperature | Sensor | Complex | °C |
| Bluetooth Name | Diagnostic | Complex | — |
| Device Status | Diagnostic | Simple | — |

</details>

<!-- ENTITIES_END -->

# Issues
If you encounter any problems while using the integration, please [open an issue](https://github.com/JortvanSchijndel/FusionSolarPlus/issues).
Be sure to include as much relevant information as possible, this helps with troubleshooting and speeds up the process.

# Development

To contribute or run FusionSolarPlus locally, follow these steps:

1. **Clone the repository:**
   ```bash
   git clone https://github.com/JortvanSchijndel/FusionSolarPlus.git && cd FusionSolarPlus
   ```
2. **Open in VS Code or PyCharm Dev Container:**
   - Run `code .`
   - Open the Command Palette (`Cmd+Shift+P` / `Ctrl+Shift+P`) and select **`Dev Containers: Rebuild and Reopen in Container`**.
4. **Run Home Assistant or Checks via `scripts/start`:**
   ```bash
   ./scripts/start
   ```
   Available options:
   - **`1` / `2` / `3`**: Start a local Home Assistant instance on `http://localhost:8123` (latest release, beta, or currently installed version).
   - **`4` (`./scripts/start test`)**: Run the full `pytest` test suite (`tests/`).
   - **`5` (`./scripts/start check`)**: Run the **Pre-Release Check** (runs all `pytest` tests, formats with `ruff format`, and lints with `ruff check`).

> [!IMPORTANT]
> Before opening a Pull Request, you **must** run option **`5` (`./scripts/start check`)** and ensure all tests & `ruff` formatting/linting pass without errors.

# ❤️ Sponsors
Special thanks to my sponsors!<br>
<a href="https://github.com/wichtounet"><img src="https://images.weserv.nl/?url=github.com/wichtounet.png&mask=hexagon&w=80&h=80"/></a>
<a href="https://github.com/roman893"><img src="https://images.weserv.nl/?url=github.com/roman893.png&mask=hexagon&w=80&h=80"/></a>
<a href="https://github.com/vladocaniga"><img src="https://images.weserv.nl/?url=github.com/vladocaniga.png&mask=hexagon&w=80&h=80"/></a>
<br>Want to join them? Check out my sponsor page [here!](https://github.com/sponsors/JortvanSchijndel)

# Legal Notice
This integration for Home Assistant uses a custom heavily modified version of [FusionSolarPy](https://github.com/jgriss/FusionSolarPy).


