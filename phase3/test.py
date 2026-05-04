import logging

import duckdb

from constants import DB_PATH

logger = logging.getLogger("phase3.test")

# Test script to verify that the DuckDB database is set up correctly and can be queried.

def check_required_tables(conn: duckdb.DuckDBPyConnection) -> None:
    """Fail early if the expected warehouse tables are missing."""
    required_tables = {"dim_country", "dim_year", "fact_development_data"}

    existing_tables = {
        row[0]
        for row in conn.execute("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'main'
        """).fetchall()
    }

    missing = required_tables - existing_tables
    if missing:
        raise ValueError(f"Missing required tables in DuckDB warehouse: {sorted(missing)}")


def print_query_result(conn: duckdb.DuckDBPyConnection, title: str, sql: str) -> None:
    """Run a query and print its result nicely."""
    print("\n" + "=" * 100)
    print(title)
    print("=" * 100)

    df = conn.execute(sql).fetchdf()

    if df.empty:
        print("No rows returned.")
    else:
        print(df.to_string(index=False))

def run_analysis_showcase() -> bool:
    """
    Run 10 sample analytical queries to verify the warehouse is ready for analysis.

    Returns:
        bool: True if all showcase queries ran successfully, False otherwise.
    """
    db_path = DB_PATH

    try:
        if not db_path.exists():
            raise FileNotFoundError(f"DuckDB database not found at: {db_path}")

        logger.info(f"\nUsing DuckDB database: {db_path}")

        with duckdb.connect(str(db_path)) as conn:
            check_required_tables(conn)

            # Optional quick sanity summary
            logger.info("Running warehouse sanity check...")

            print_query_result(conn, "WAREHOUSE SANITY CHECK", "SELECT 'dim_country' AS table_name, COUNT(*) AS row_count FROM dim_country UNION ALL SELECT 'dim_year' AS table_name, COUNT(*) AS row_count FROM dim_year UNION ALL SELECT 'fact_development_data' AS table_name, COUNT(*) AS row_count FROM fact_development_data")

            queries = [
                (
                    "Example Query 1: Top 10 countries with the highest average life expectancy in the 21st century",
                    """
                    SELECT
                        c.country_name,
                        ROUND(AVG(f.life_expectancy_total), 2) AS avg_life_expectancy_years
                    FROM fact_development_data f
                    JOIN dim_country c
                        ON f.country_key = c.country_key
                    JOIN dim_year y
                        ON f.year_key = y.year_key
                    WHERE y.year >= 2001
                      AND f.life_expectancy_total IS NOT NULL
                    GROUP BY c.country_name
                    ORDER BY avg_life_expectancy_years DESC
                    LIMIT 10
                    """
                ),
                (
                    "Example Query 2: Top 10 countries with the highest GDP per capita in the latest available year",
                    """
                    WITH latest_year AS (
                        SELECT MAX(year) AS latest_year
                        FROM dim_year
                    )
                    SELECT
                        c.country_name,
                        y.year,
                        ROUND(f.gdp_per_capita_usd, 2) AS gdp_per_capita_usd
                    FROM fact_development_data f
                    JOIN dim_country c
                        ON f.country_key = c.country_key
                    JOIN dim_year y
                        ON f.year_key = y.year_key
                    CROSS JOIN latest_year ly
                    WHERE y.year = ly.latest_year
                      AND f.gdp_per_capita_usd IS NOT NULL
                    ORDER BY f.gdp_per_capita_usd DESC
                    LIMIT 10
                    """
                ),
                (
                    "Example Query 3: Average HDI by region and year",
                    """
                    SELECT
                        c.region,
                        y.year,
                        ROUND(AVG(f.hdi_score), 3) AS avg_hdi
                    FROM fact_development_data f
                    JOIN dim_country c
                        ON f.country_key = c.country_key
                    JOIN dim_year y
                        ON f.year_key = y.year_key
                    WHERE c.region IS NOT NULL
                      AND f.hdi_score IS NOT NULL
                    GROUP BY c.region, y.year
                    ORDER BY c.region, y.year
                    """
                ),
                (
                    "Example Query 4: Top 10 countries with the greatest improvement in life expectancy from first year to last year",
                    """
                    WITH bounds AS (
                        SELECT
                            MIN(year) AS first_year,
                            MAX(year) AS last_year
                        FROM dim_year
                    ),
                    country_change AS (
                        SELECT
                            c.country_name,
                            MAX(CASE WHEN y.year = b.first_year THEN f.life_expectancy_total END) AS first_year_life_expectancy,
                            MAX(CASE WHEN y.year = b.last_year THEN f.life_expectancy_total END) AS last_year_life_expectancy
                        FROM fact_development_data f
                        JOIN dim_country c
                            ON f.country_key = c.country_key
                        JOIN dim_year y
                            ON f.year_key = y.year_key
                        CROSS JOIN bounds b
                        GROUP BY c.country_name
                    )
                    SELECT
                        country_name,
                        ROUND(first_year_life_expectancy, 2) AS first_year_life_expectancy,
                        ROUND(last_year_life_expectancy, 2) AS last_year_life_expectancy,
                        ROUND(last_year_life_expectancy - first_year_life_expectancy, 2) AS improvement_years
                    FROM country_change
                    WHERE first_year_life_expectancy IS NOT NULL
                      AND last_year_life_expectancy IS NOT NULL
                    ORDER BY improvement_years DESC
                    LIMIT 10
                    """
                ),
                (
                    "Example Query 5: Top 10 countries by population density",
                    """
                    SELECT
                        country_name,
                        ROUND(area, 2) AS area_sq_km,
                        population,
                        ROUND((population / area), 2) AS population_density
                    FROM dim_country
                                        WHERE area IS NOT NULL
                                            AND area > 0
                                            AND population IS NOT NULL
                    ORDER BY population_density DESC
                    LIMIT 10
                    """
                ),
                (
                    "Example Query 6: Average infant mortality by region during COVID period vs post-COVID period",
                    """
                    SELECT
                        c.region,
                        CASE
                            WHEN y.is_covid_period THEN 'COVID Period'
                            ELSE 'Post-COVID Period'
                        END AS period_type,
                        ROUND(AVG(f.infant_mortality_rate_total), 2) AS avg_infant_mortality_per_1000
                    FROM fact_development_data f
                    JOIN dim_country c
                        ON f.country_key = c.country_key
                    JOIN dim_year y
                        ON f.year_key = y.year_key
                    WHERE c.region IS NOT NULL
                      AND f.infant_mortality_rate_total IS NOT NULL
                      AND y.year >= 2020
                    GROUP BY c.region, period_type
                    ORDER BY c.region, period_type
                    """
                ),
                (
                    "Example Query 7: Top 10 countries with the strongest average annual GDP growth",
                    """
                    SELECT
                        c.country_name,
                        ROUND(AVG(f.gdp_growth_annual_pct), 2) AS avg_gdp_growth_pct
                    FROM fact_development_data f
                    JOIN dim_country c
                        ON f.country_key = c.country_key
                    WHERE f.gdp_growth_annual_pct IS NOT NULL
                    GROUP BY c.country_name
                    ORDER BY avg_gdp_growth_pct DESC
                    LIMIT 10
                    """
                ),
                (
                    "Example Query 8: Average health expenditure (% of GDP) by region over time",
                    """
                    SELECT
                        c.region,
                        y.year,
                        ROUND(AVG(f.health_expenditure_pct_gdp), 2) AS avg_health_expenditure_pct_gdp
                    FROM fact_development_data f
                    JOIN dim_country c
                        ON f.country_key = c.country_key
                    JOIN dim_year y
                        ON f.year_key = y.year_key
                    WHERE c.region IS NOT NULL
                      AND f.health_expenditure_pct_gdp IS NOT NULL
                    GROUP BY c.region, y.year
                    ORDER BY c.region, y.year
                    """
                ),
                (
                    "Example Query 9: Correlation between GDP per capita and life expectancy by region",
                    """
                    SELECT
                        c.region,
                        COUNT(*) AS observations,
                        ROUND(CORR(f.gdp_per_capita_usd, f.life_expectancy_total), 4) AS corr_gdp_per_capita_vs_life_expectancy
                    FROM fact_development_data f
                    JOIN dim_country c
                        ON f.country_key = c.country_key
                    WHERE c.region IS NOT NULL
                      AND f.gdp_per_capita_usd IS NOT NULL
                      AND f.life_expectancy_total IS NOT NULL
                    GROUP BY c.region
                    HAVING COUNT(*) >= 5
                    ORDER BY corr_gdp_per_capita_vs_life_expectancy DESC
                    """
                ),
                (
                    "Example Query 10: Latest-year regional snapshot of key development indicators",
                    """
                    WITH latest_year AS (
                        SELECT MAX(year) AS latest_year
                        FROM dim_year
                    )
                    SELECT
                        c.region,
                        y.year,
                        ROUND(AVG(f.life_expectancy_total), 2) AS avg_life_expectancy,
                        ROUND(AVG(f.gdp_per_capita_usd), 2) AS avg_gdp_per_capita_usd,
                        ROUND(AVG(f.hdi_score), 3) AS avg_hdi,
                        ROUND(AVG(f.education_expenditure_pct_gdp), 2) AS avg_education_expenditure_pct_gdp
                    FROM fact_development_data f
                    JOIN dim_country c
                        ON f.country_key = c.country_key
                    JOIN dim_year y
                        ON f.year_key = y.year_key
                    CROSS JOIN latest_year ly
                    WHERE y.year = ly.latest_year
                      AND c.region IS NOT NULL
                    GROUP BY c.region, y.year
                    ORDER BY avg_hdi DESC
                    """
                ),
            ]

            for title, sql in queries:
                print_query_result(conn, title, sql)

        logger.info("\nAll 10 showcase queries ran successfully.")
        return True

    except Exception as e:
        logger.error(f"\nAnalysis showcase failed: {e}")
        return False


if __name__ == "__main__":
    run_analysis_showcase()