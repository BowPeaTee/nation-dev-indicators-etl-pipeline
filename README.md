
# Capstone ETL Pipeline

This project is a command-line ETL pipeline that collects public development data, standardises it into a single analytics-ready dataset, and loads it into a DuckDB warehouse. The pipeline is organised into three phases so extraction, transformation, and loading can be run independently or end to end.

## Architecture Overview

The pipeline follows a simple staged architecture:

```text
Public APIs / CSV sources
        |
        v
Phase 1: Extract
  - World Bank indicators
  - REST Countries metadata
  - UNDP HDI time series
        |
        v
data/raw/
        |
        v
Phase 2: Transform
  - clean and type-cast datasets
  - standardise country names
  - impute missing values
  - validate integrated dataset
        |
        v
data/processed/integrated_data.parquet
        |
        v
Phase 3: Load
  - build DuckDB star schema
  - upsert dimensions and fact table
  - run optional showcase queries
        |
        v
data/db/warehouse.duckdb
```

## Project Structure

- `main.py` — Main CLI entry point and pipeline controller
- `constants.py` — Shared pipeline constants (paths, retries, validation thresholds, mappings)
- `phase1/` — Phase 1 extraction tasks
  - `extraction_utils.py` — shared retry/error-handling helpers for extraction tasks
  - `task_1_1_world_bank.py` — World Bank indicators extraction
  - `task_1_2_rest_countries.py` — REST Countries API extraction
  - `task_1_3_hdi.py` — UNDP HDI CSV extraction
- `phase2/` — Phase 2 transformation tasks
  - `transform.py` — data cleaning, standardising, and integration
- `phase3/` — Phase 3 loading tasks
  - `load.py` — DuckDB warehouse creation and loading.
  - `test.py` — sample analytical queries against the warehouse.
- `data/` — Output data directory (raw data, integrated parquet, and duckdb file)
  - `raw/` - raw source outputs and per-task run logs.
  - `processed/` - integrated Parquet dataset.
  - `db/` - DuckDB warehouse file.
- `capenv/` — (Optional) Python virtual environment

## Prerequisites

- Python 3.10+
- All dependencies installed (see below)
- (Recommended) Use a virtual environment (e.g., `venv`)

## Setup

1. Clone or download the repository.
2. Create and activate a virtual environment.

   ```powershell
   python -m venv capenv
   .\capenv\Scripts\activate
   ```

3. Install dependencies.

   ```powershell
   pip install -r requirements.txt
   ```

## Running the Pipeline

The main entry point is `main.py`. You can run one or more phases using the `--phases` argument:

### Examples

```powershell
python main.py --phases 1
python main.py --phases 2 3
python main.py --phases all
```

Phase meanings:

- `1` - Extract raw data from all configured source systems.
- `2` - Transform and validate the raw data into a single Parquet dataset.
- `3` - Load the processed dataset into the DuckDB warehouse.
- `all` - Run phases 1, 2, and 3 in sequence.

Important execution rules:

- If a phase fails, the pipeline stops immediately.
- Phase 2 expects Phase 1 outputs to already exist in `data/raw/`.
- Phase 3 expects `data/processed/integrated_data.parquet` from Phase 2.
- After a successful Phase 3 run, the CLI optionally prompts to run sample warehouse queries.

For built-in usage help:

```powershell
python main.py --help
```

## Phase 1: Extraction

Phase 1 downloads the raw source data and stores each source in its own folder under `data/raw/`. The phase is split into three task modules that run in order.

### Task 1.1: World Bank indicators

This task uses `wbgapi` to download development indicators for 20 selected countries over the 2010-2024 period.

It pulls data from two World Bank databases:

- Health, nutrition, population, labour, and education indicators from database 16.
- GDP and GDP per-capita indicators from database 2.

The two extracts are merged on `country` and `year` and saved as:

- `data/raw/world_bank/world_bank_data.csv`
The captured metrics are logged in:
- `data/raw/world_bank/world_bank_data_runlog.json`

### Task 1.2: REST Countries reference data

This task calls the REST Countries API and stores country-level descriptive metadata used later to enrich the analytical dataset.

Fields requested:

- country name
- capital
- region
- subregion
- area
- population

Outputs:

- `data/raw/rest_countries/rest_countries_data.json`
- `data/raw/rest_countries/rest_countries_data_runlog.json`

### Task 1.3: UNDP HDI time series

This task downloads the UNDP Human Development Report composite indices time-series CSV. It provides HDI-related indicators such as HDI, GDI, GII, and mean years of schooling.

Outputs:

- `data/raw/hdi/HDR25_Composite_indices_complete_time_series.csv`
- `data/raw/hdi/hdi_download_runlog.json`

### Phase 1 outputs and monitoring

Each extraction task records a structured JSON run log with:

- start time
- end time
- duration in seconds
- output file size in MB
- record count
- success or failure status

If any extraction fails, the failure is logged and the pipeline stops before moving to later phases.

## Phase 2: Transformation

Phase 2 reads all raw outputs, cleans them, aligns them to a shared country-year grain, validates the integrated dataset, and writes the final processed Parquet file.

The main implementation lives in `phase2/transform.py` and is organised into four internal tasks.

### Task 2.1: Load and clean source data

This task loads all Phase 1 outputs into pandas DataFrames and applies source-specific cleaning rules.

World Bank cleaning steps:

- remove rows missing `country` or `year`
- drop indicator columns with more than 50% missing values
- sort by country and year
- interpolate missing numeric values within each country
- apply forward-fill and backward-fill for edge gaps
- convert the numeric indicator columns to the expected data types

REST Countries cleaning steps:

- filter the API response down to the 20 target countries
- retain only the geographic and demographic columns used downstream
- normalise `area` and `population` to numeric types

HDI cleaning steps:

- keep only the target countries and required HDI-related metrics
- reshape the source from wide yearly columns into long `country` plus `year` rows
- generate missing 2024 values using recent-year linear extrapolation when needed
- clamp bounded indicators such as HDI and GII to valid ranges
- convert metric columns to numeric types

### Task 2.2: Integrate datasets

After cleaning, the three datasets are standardised to a common country naming convention and merged into one integrated DataFrame.

Integration logic:

- World Bank ISO3 country codes are mapped to common country names.
- HDI official names are mapped to the same common country names.
- World Bank and HDI are merged on `country` and `year`.
- REST Countries data is merged on `country` to append stable country metadata.

The resulting dataset has one row per country per year and combines economic, health, education, and country reference attributes.

### Task 2.3: Data quality validation

Phase 2 uses Great Expectations to validate the integrated dataset before it is written out.

The implemented validation rules are:

- `country` and `year` must not be null
- numeric and integer columns must match expected data types
- `region` must be one of `Africa`, `Americas`, `Asia`, `Europe`, or `Oceania`
- row count must remain within a reasonable range for the selected country/year scope
- each `country` plus `year` pair must be unique

If any rule fails, Phase 2 stops and the Parquet output is not produced.

### Task 2.4: Save processed data

The final validated dataset is saved as:

- `data/processed/integrated_data.parquet`

Phase 2 also tracks operational metrics, in `phase2\transform_metrics.log`, including:

- transformation latency
- data quality score
- records dropped
- records modified during cleaning

## Phase 3: Load

Phase 3 reads the integrated Parquet file and loads it into a DuckDB warehouse designed as a star schema for analytics.

### Warehouse design

The warehouse contains:

- `dim_country` for stable country attributes such as capital, region, subregion, area, and population
- `dim_year` for year-level attributes such as decade grouping, COVID-period flag, and offset from the first year
- `fact_development_data` for year-varying development indicators at the `country` plus `year` grain

The loading logic performs idempotent upserts so rerunning the load refreshes existing rows instead of blindly duplicating them.

### Schema Architecture

The schema separates:

- **Dimensions**: descriptive and relatively stable attributes
- **Facts**: measurable indicators analyzed across country and year

This design improves readability, reduces redundancy, and makes analytical queries easier to write and maintain.

#### 1. Dimension Table: `dim_country`

This table stores country-level descriptive attributes and stable country metadata.  
A surrogate key (`country_key`) is used as the primary key.

| Column Name | Data Type | Description |
| :--- | :--- | :--- |
| `country_key` | Integer (PK) | Unique surrogate key for each country. |
| `country_name` | String | Name of the country. |
| `capital` | String | Capital city of the country. |
| `region` | String | Broad geographic region (e.g., Asia, Europe, Americas). |
| `subregion` | String | More specific geographic subregion (e.g., Southern Asia). |
| `area` | Numeric | Total country area. |
| `population` | Integer / Numeric | Stable population value stored once per country. |

- `population` is stored in `dim_country` because it remains constant for each country across all years.

---

#### 2. Dimension Table: `dim_year`

This table stores year-level analytical attributes derived from the actual years present in the parquet dataset.

| Column Name | Data Type | Description |
| :--- | :--- | :--- |
| `year_key` | Integer (PK) | Primary key for the year dimension. |
| `year` | Integer | Calendar year. |
| `decade` | String | Decade grouping (e.g., `2010s`, `2020s`). |
| `is_covid_period` | Boolean | Flag indicating whether the year falls in the COVID impact period. |
| `years_from_start` | Integer | Relative offset from the minimum year present in the dataset. |

---

#### 3. Fact Table: `fact_development_data`

This table stores all year-varying quantitative development indicators.

It connects to the two dimensions using:

- `country_key` → `dim_country`
- `year_key` → `dim_year`

Keys

- `country_key` (Foreign Key → `dim_country`)
- `year_key` (Foreign Key → `dim_year`)

##### Demographic Metrics

- `population_female_pct`: Female share of the total population.
- `population_male_pct`: Male share of the total population.
- `population_growth_annual_pct`: Annual population growth percentage.
- `birth_rate_crude`: Crude birth rate (per 1,000 people).
- `death_rate_crude`: Crude death rate (per 1,000 people).

##### Economic Metrics

- `gdp_annual_usd`: Total GDP in current US$.
- `gdp_growth_annual_pct`: Annual GDP growth percentage.
- `gdp_per_capita_usd`: GDP per capita in current US$.
- `gdp_growth_per_capita_pct`: Annual GDP per capita growth percentage.
- `gni_per_capita_atlas_usd`: GNI per capita (Atlas method, current US$).
- `labor_force_total`: Total labor force.
- `labor_force_female_pct`: Female share of the labor force.

##### Health Metrics

- `life_expectancy_total`: Total life expectancy at birth.
- `life_expectancy_female`: Female life expectancy at birth.
- `life_expectancy_male`: Male life expectancy at birth.
- `infant_mortality_rate_total`: Total infant mortality rate (per 1,000 live births).
- `infant_mortality_rate_female`: Female infant mortality rate.
- `infant_mortality_rate_male`: Male infant mortality rate.
- `health_expenditure_pct_gdp`: Health expenditure as % of GDP.
- `health_expenditure_per_capita_usd`: Health expenditure per capita.
- `out_of_pocket_expenditure_pct`: Out-of-pocket health expenditure as % of current health expenditure.
- `out_of_pocket_expenditure_per_capita_usd`: Out-of-pocket health expenditure per capita.
- `hypertension_prevalence_pct`: Prevalence of hypertension (% of adults aged 30-79).
- `overweight_prevalence_pct`: Prevalence of overweight (% of adults).

##### Social and Educational Metrics

- `hdi_score`: Human Development Index.
- `hdi_f_score`: Female Human Development Index.
- `gdi_score`: Gender Development Index.
- `gii_score`: Gender Inequality Index.
- `mys_score`: Mean years of schooling.
- `mys_f_score`: Female mean years of schooling.
- `mys_m_score`: Male mean years of schooling.
- `education_expenditure_pct_gdp`: Government expenditure on education (% of GDP).

---

### Load outputs

- `data/db/warehouse.duckdb`
- `phase3/load_metrics.log`

### Post-load verification

The loader measures runtime, verifies dimension and fact row counts against the processed dataset, and records the warehouse file size. After a successful load, `phase3/test.py` can run a set of showcase analytical queries such as:

- average life expectancy by country
- GDP per capita rankings for the latest year
- regional HDI trends over time
- life expectancy improvement across the dataset range
- population density and health spending comparisons

## Output Summary

After a full successful run, the main artifacts are:

- `data/raw/world_bank/world_bank_data.csv`
- `data/raw/rest_countries/rest_countries_data.json`
- `data/raw/hdi/HDR25_Composite_indices_complete_time_series.csv`
- `data/processed/integrated_data.parquet`
- `data/db/warehouse.duckdb`

## Typical Workflow

For a clean end-to-end run:

```powershell
python main.py --phases all
```

For iterative development:

- rerun Phase 1 when source data definitions or extraction logic changes
- rerun Phase 2 when cleaning, mappings, or quality rules change
- rerun Phase 3 when the processed Parquet file changes
