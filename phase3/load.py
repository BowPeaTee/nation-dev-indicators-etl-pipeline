from __future__ import annotations

from datetime import datetime
from pathlib import Path
import logging
import time

import duckdb
import pandas as pd
from constants import DB_PATH, PARQUET_FILE_PATH, COLUMN_MAPPING

logger = logging.getLogger("phase3.load")
LOG_PATH = Path("phase3/load_metrics.log")

def setup_database(conn: duckdb.DuckDBPyConnection) -> None:
    """Create sequences and tables for the star schema."""

    # Sequence for country surrogate key
    conn.execute("CREATE SEQUENCE IF NOT EXISTS seq_country_key;")

    # 1. Country Dimension
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dim_country (
            country_key INTEGER DEFAULT nextval('seq_country_key') PRIMARY KEY,
            country_name VARCHAR UNIQUE,
            capital VARCHAR,
            region VARCHAR,
            subregion VARCHAR,
            area DOUBLE,
            population BIGINT
        );
    """)

    # 2. Year Dimension
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dim_year (
            year_key INTEGER PRIMARY KEY,
            year INTEGER UNIQUE NOT NULL,
            decade VARCHAR NOT NULL,
            is_covid_period BOOLEAN NOT NULL,
            years_from_start INTEGER NOT NULL
        );
    """)
    
    # 3. Create Fact Table
    # Composite PRIMARY KEY (country_key, year_key) is used for idempotent UPSERTs
    conn.execute("""
        CREATE TABLE IF NOT EXISTS fact_development_data (
            country_key INTEGER,
            year_key INTEGER,

            -- Demographic
            population_female_pct DOUBLE,
            population_male_pct DOUBLE,
            population_growth_annual_pct DOUBLE,
            birth_rate_crude DOUBLE,
            death_rate_crude DOUBLE,

            -- Economic
            gdp_annual_usd DOUBLE,
            gdp_growth_annual_pct DOUBLE,
            gdp_per_capita_usd DOUBLE,
            gdp_growth_per_capita_pct DOUBLE,
            gni_per_capita_atlas_usd DOUBLE,
            labor_force_total DOUBLE,
            labor_force_female_pct DOUBLE,

            -- Health
            life_expectancy_total DOUBLE,
            life_expectancy_female DOUBLE,
            life_expectancy_male DOUBLE,
            infant_mortality_rate_total DOUBLE,
            infant_mortality_rate_female DOUBLE,
            infant_mortality_rate_male DOUBLE,
            health_expenditure_pct_gdp DOUBLE,
            health_expenditure_per_capita_usd DOUBLE,
            out_of_pocket_expenditure_pct DOUBLE,
            out_of_pocket_expenditure_per_capita_usd DOUBLE,
            hypertension_prevalence_pct DOUBLE,
            overweight_prevalence_pct DOUBLE,

            -- Social
            hdi_score DOUBLE,
            hdi_f_score DOUBLE,
            gdi_score DOUBLE,
            gii_score DOUBLE,
            mys_score DOUBLE,
            mys_f_score DOUBLE,
            mys_m_score DOUBLE,
            education_expenditure_pct_gdp DOUBLE,

            PRIMARY KEY (country_key, year_key),
            FOREIGN KEY (country_key) REFERENCES dim_country(country_key),
            FOREIGN KEY (year_key) REFERENCES dim_year(year_key)
        );
    """)

def load_dim_year(conn: duckdb.DuckDBPyConnection) -> None:
    """Populate dim_year using years from the staging table."""

    conn.execute("""
        INSERT INTO dim_year (
            year_key,
            year,
            decade,
            is_covid_period,
            years_from_start
        )
        WITH distinct_years AS (
            SELECT DISTINCT year
            FROM staging_data
            WHERE year IS NOT NULL
        ),
        year_bounds AS (
            SELECT MIN(year) AS min_year
            FROM distinct_years
        )
        SELECT
            y.year AS year_key,
            y.year,
            CAST(FLOOR(y.year / 10) * 10 AS VARCHAR) || 's' AS decade,
            CASE
                WHEN y.year BETWEEN 2020 AND 2022 THEN TRUE
                ELSE FALSE
            END AS is_covid_period,
            y.year - b.min_year AS years_from_start
        FROM distinct_years y
        CROSS JOIN year_bounds b
        ON CONFLICT (year_key) DO UPDATE SET
            decade = EXCLUDED.decade,
            is_covid_period = EXCLUDED.is_covid_period,
            years_from_start = EXCLUDED.years_from_start;
    """)

def load_data(conn: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Reads the parquet file, maps columns, and performs idempotent upserts."""
    
    df = pd.read_parquet(PARQUET_FILE_PATH)
    
    # Rename columns and register the dataframe as a virtual DuckDB table
    df_mapped = df.rename(columns=COLUMN_MAPPING)
    conn.register('staging_data', df_mapped)

    logger.info("Upserting into dim_year...")
    load_dim_year(conn)

    logger.info("Upserting into dim_country...")
    conn.execute("""
        INSERT INTO dim_country (
            country_name,
            capital,
            region,
            subregion,
            area,
            population
        )
        SELECT
            DISTINCT country_name, capital, region, subregion, area, population
        FROM staging_data
        ON CONFLICT (country_name) DO UPDATE SET
            capital = EXCLUDED.capital,
            region = EXCLUDED.region,
            subregion = EXCLUDED.subregion,
            area = EXCLUDED.area,
            population = EXCLUDED.population;
    """)

    logger.info("Upserting into fact_development_data...")
    conn.execute("""
        INSERT INTO fact_development_data (
            country_key,
            year_key,
            population_female_pct,
            population_male_pct,
            population_growth_annual_pct,
            birth_rate_crude,
            death_rate_crude,
            gdp_annual_usd,
            gdp_growth_annual_pct,
            gdp_per_capita_usd,
            gdp_growth_per_capita_pct,
            gni_per_capita_atlas_usd,
            labor_force_total,
            labor_force_female_pct,
            life_expectancy_total,
            life_expectancy_female,
            life_expectancy_male,
            infant_mortality_rate_total,
            infant_mortality_rate_female,
            infant_mortality_rate_male,
            health_expenditure_pct_gdp,
            health_expenditure_per_capita_usd,
            out_of_pocket_expenditure_pct,
            out_of_pocket_expenditure_per_capita_usd,
            hypertension_prevalence_pct,
            overweight_prevalence_pct,
            hdi_score,
            hdi_f_score,
            gdi_score,
            gii_score,
            mys_score,
            mys_f_score,
            mys_m_score,
            education_expenditure_pct_gdp
        )
        SELECT
            d.country_key,
            y.year_key,
            s.population_female_pct,
            s.population_male_pct,
            s.population_growth_annual_pct,
            s.birth_rate_crude,
            s.death_rate_crude,
            s.gdp_annual_usd,
            s.gdp_growth_annual_pct,
            s.gdp_per_capita_usd,
            s.gdp_growth_per_capita_pct,
            s.gni_per_capita_atlas_usd,
            s.labor_force_total,
            s.labor_force_female_pct,
            s.life_expectancy_total,
            s.life_expectancy_female,
            s.life_expectancy_male,
            s.infant_mortality_rate_total,
            s.infant_mortality_rate_female,
            s.infant_mortality_rate_male,
            s.health_expenditure_pct_gdp,
            s.health_expenditure_per_capita_usd,
            s.out_of_pocket_expenditure_pct,
            s.out_of_pocket_expenditure_per_capita_usd,
            s.hypertension_prevalence_pct,
            s.overweight_prevalence_pct,
            s.hdi_score,
            s.hdi_f_score,
            s.gdi_score,
            s.gii_score,
            s.mys_score,
            s.mys_f_score,
            s.mys_m_score,
            s.education_expenditure_pct_gdp
        FROM staging_data s
        JOIN dim_country d
            ON s.country_name = d.country_name
        JOIN dim_year y
            ON s.year = y.year
        ON CONFLICT (country_key, year_key) DO UPDATE SET
            population_female_pct = EXCLUDED.population_female_pct,
            population_male_pct = EXCLUDED.population_male_pct,
            population_growth_annual_pct = EXCLUDED.population_growth_annual_pct,
            birth_rate_crude = EXCLUDED.birth_rate_crude,
            death_rate_crude = EXCLUDED.death_rate_crude,
            gdp_annual_usd = EXCLUDED.gdp_annual_usd,
            gdp_growth_annual_pct = EXCLUDED.gdp_growth_annual_pct,
            gdp_per_capita_usd = EXCLUDED.gdp_per_capita_usd,
            gdp_growth_per_capita_pct = EXCLUDED.gdp_growth_per_capita_pct,
            gni_per_capita_atlas_usd = EXCLUDED.gni_per_capita_atlas_usd,
            labor_force_total = EXCLUDED.labor_force_total,
            labor_force_female_pct = EXCLUDED.labor_force_female_pct,
            life_expectancy_total = EXCLUDED.life_expectancy_total,
            life_expectancy_female = EXCLUDED.life_expectancy_female,
            life_expectancy_male = EXCLUDED.life_expectancy_male,
            infant_mortality_rate_total = EXCLUDED.infant_mortality_rate_total,
            infant_mortality_rate_female = EXCLUDED.infant_mortality_rate_female,
            infant_mortality_rate_male = EXCLUDED.infant_mortality_rate_male,
            health_expenditure_pct_gdp = EXCLUDED.health_expenditure_pct_gdp,
            health_expenditure_per_capita_usd = EXCLUDED.health_expenditure_per_capita_usd,
            out_of_pocket_expenditure_pct = EXCLUDED.out_of_pocket_expenditure_pct,
            out_of_pocket_expenditure_per_capita_usd = EXCLUDED.out_of_pocket_expenditure_per_capita_usd,
            hypertension_prevalence_pct = EXCLUDED.hypertension_prevalence_pct,
            overweight_prevalence_pct = EXCLUDED.overweight_prevalence_pct,
            hdi_score = EXCLUDED.hdi_score,
            hdi_f_score = EXCLUDED.hdi_f_score,
            gdi_score = EXCLUDED.gdi_score,
            gii_score = EXCLUDED.gii_score,
            mys_score = EXCLUDED.mys_score,
            mys_f_score = EXCLUDED.mys_f_score,
            mys_m_score = EXCLUDED.mys_m_score,
            education_expenditure_pct_gdp = EXCLUDED.education_expenditure_pct_gdp;
    """)

    return df_mapped

def print_metrics(
    conn: duckdb.DuckDBPyConnection,
    df_original: pd.DataFrame,
    load_duration: float,
    warehouse_line: str,
) -> None:
    """Print ETL metrics and write them to load_metrics.log."""
    lines = []

    lines.append("=" * 80)
    lines.append(f"Load Run Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    lines.append(f"Load Time: {load_duration:.4f} seconds")

    # Expected counts
    expected_countries = df_original['country_name'].nunique()
    expected_years = df_original['year'].nunique()
    expected_facts = len(df_original)

    # Actual counts
    actual_countries = conn.execute("SELECT COUNT(*) FROM dim_country").fetchone()[0]
    actual_years = conn.execute("SELECT COUNT(*) FROM dim_year").fetchone()[0]
    actual_facts = conn.execute("SELECT COUNT(*) FROM fact_development_data").fetchone()[0]

    lines.append("")
    lines.append("Row Count Verification:")

    if actual_countries == expected_countries:
        lines.append(
            f"[PASS] dim_country: {actual_countries} rows matches expected {expected_countries} distinct countries."
        )
    else:
        lines.append(
            f"[FAIL] dim_country: Expected {expected_countries}, got {actual_countries}."
        )

    if actual_years == expected_years:
        lines.append(
            f"[PASS] dim_year: {actual_years} rows matches expected {expected_years} distinct years."
        )
    else:
        lines.append(
            f"[FAIL] dim_year: Expected {expected_years}, got {actual_years}."
        )

    if actual_facts == expected_facts:
        lines.append(
            f"[PASS] fact_development_data: {actual_facts} rows matches expected {expected_facts} total records."
        )
    else:
        lines.append(
            f"[FAIL] fact_development_data: Expected {expected_facts}, got {actual_facts}."
        )

    lines.append("")
    lines.append(warehouse_line)
    lines.append("=" * 80)

    # Log to terminal
    logger.info("\n".join(lines))

    # Write to log file
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("w", encoding="utf-8") as log_file:
        log_file.write("\n")
        for line in lines:
            log_file.write(line + "\n")


def get_warehouse_size_line(db_path: Path) -> str:
    """Return a friendly warehouse size line for reporting."""
    if not db_path.exists():
        return f"Warehouse file not found at {db_path}"

    size_bytes = db_path.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    return f"Warehouse Size: {size_mb:.2f} MB ({size_bytes} bytes)"

def load_into_duckdb() -> bool:
    """Phase 3: Load data into DuckDB warehouse with star schema.
    
    Returns:
        bool: True if load succeeded, False otherwise.
    """
    try:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)

        logger.info("Setting up database schema...")

        with duckdb.connect(str(DB_PATH)) as conn:
            setup_database(conn)

            logger.info(f"Reading and loading data from {PARQUET_FILE_PATH}...")

            start_time = time.time()
            
            # Load the data and capture the DataFrame for verification
            df = load_data(conn)
            
            # End the timer after all load operations are complete
            end_time = time.time()
            load_duration = end_time - start_time
            
            conn.execute("CHECKPOINT;")
            warehouse_line = get_warehouse_size_line(DB_PATH)

            print_metrics(conn, df, load_duration, warehouse_line)

        return True

    except Exception as exc:
        logger.exception("Phase 3 load failed: %s", exc)
        return False

if __name__ == "__main__":
    load_into_duckdb()
