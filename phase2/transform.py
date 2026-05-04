import pandas as pd
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from dataclasses import dataclass
from typing import Optional
import great_expectations as gx
from great_expectations import expectations as gxe
from constants import (
    RAW_WB_CSV, RAW_REST_JSON, RAW_HDI_CSV, PARQUET_FILE_PATH,
    YEAR_START, YEAR_END,
    COUNTRIES_COMMON, COUNTRIES_HDI_OFFICIAL,
    ISO3_TO_COMMON, OFFICIAL_TO_COMMON,
    MISSING_VALUE_THRESHOLD, MIN_EXPECTED_ROWS, MAX_EXPECTED_ROWS, VALID_WORLD_REGIONS,
)

logger = logging.getLogger("phase2.transform")

# File paths
WB_CSV = str(RAW_WB_CSV)
REST_JSON = str(RAW_REST_JSON)
HDI_CSV = str(RAW_HDI_CSV)


@dataclass
class TransformMetrics:
    """Track transformation metrics for auditing and monitoring"""
    data_quality_score: float = 0.0
    records_dropped: int = 0  # Total records dropped across all datasets
    records_modified: int = 0  # Total records modified during cleaning
    transformation_latency: float = 0.0  # Total end-to-end latency in seconds


class DataTransformer:
    """Data transformation pipeline with metrics tracking"""
    
    def __init__(self) -> None:
        """Initialize transformer with empty dataframes and metrics"""
        self.df_world_bank: Optional[pd.DataFrame] = None
        self.df_hdi: Optional[pd.DataFrame] = None
        self.df_rest: Optional[pd.DataFrame] = None
        self.df_integrated: Optional[pd.DataFrame] = None
        self.metrics: TransformMetrics = TransformMetrics()
        self.logger: logging.Logger = logger
    
    def task_2_1_load_and_clean(self) -> bool:
        """Load and clean data from all three sources.
        
        Loads World Bank CSV, REST Countries JSON, and HDI CSV files.
        Performs data type corrections, missing value imputation via linear
        interpolation, and country name standardization.
        
        Returns:
            bool: True if load and clean succeeded, False on any error.
        """
        
        try:
            # Load World Bank CSV
            self.df_world_bank = pd.read_csv(WB_CSV)
            wb_initial_count = len(self.df_world_bank)
            
            # Load REST Countries JSON and filter columns
            with open(REST_JSON, 'r', encoding='utf-8') as f:
                rest_data = json.load(f)
            
            country_list = COUNTRIES_COMMON
            rest_rows = []
            for country in rest_data:
                common_name = country.get('name', {}).get('common')
                if common_name in country_list:
                    row = {
                        'country': common_name,
                        'capital': country.get('capital', [None])[0] if country.get('capital') else None,
                        'region': country.get('region'),
                        'subregion': country.get('subregion'),
                        'area': country.get('area'),
                        'population': country.get('population')
                    }
                    rest_rows.append(row)
            self.df_rest = pd.DataFrame(rest_rows)
            
            # Load HDI CSV and filter columns
            df_hdi_raw = pd.read_csv(HDI_CSV, encoding='latin1')
            hdi_cols = ['country']
            hdi_metrics = ['hdi', 'mys', 'gdi', 'hdi_f', 'mys_f', 'mys_m', 'gii']
            years = list(range(YEAR_START, YEAR_END))
            for metric in hdi_metrics:
                for year in years:
                    colname = f"{metric}_{year}"
                    if colname in df_hdi_raw.columns:
                        hdi_cols.append(colname)

            self.df_hdi = df_hdi_raw[hdi_cols]
            
            # Filter to only the 20 countries
            country_list_hdi = COUNTRIES_HDI_OFFICIAL
            self.df_hdi = self.df_hdi[self.df_hdi['country'].isin(country_list_hdi)].reset_index(drop=True)
            
            # Reshape df_hdi using pd.wide_to_long for country-year-indicator format
            stubnames = hdi_metrics
            df_hdi_long = pd.wide_to_long(
                self.df_hdi,
                stubnames=stubnames,
                i='country',
                j='year',
                sep='_',
                suffix='\\d{4}'
            ).reset_index()
            df_hdi_long['year'] = df_hdi_long['year'].astype(int)
            self.df_hdi = df_hdi_long

            # === Handle Missing Values ===
            # Justification in df_world_bank:
            # - Indicators change gradually year-to-year for a country
            # - Linear interpolation is justified for missing values between years
            # - Forward/backward fill for edge NaNs
            # - Categorical columns (country, year) should not have missing values
            
            # Drop rows with missing country or year
            self.df_world_bank = self.df_world_bank.dropna(subset=['country', 'year'])
            wb_after_dropna = len(self.df_world_bank)
            wb_dropped_rows = wb_initial_count - wb_after_dropna
            
            # Drop columns with >50% missing
            missing_frac = self.df_world_bank.isnull().mean()
            cols_to_drop = missing_frac[missing_frac > MISSING_VALUE_THRESHOLD].index.tolist()
            for col in cols_to_drop:
                self.logger.warning("Dropping column '%s' due to %.2f%% missing values", col, missing_frac[col]*100)
            self.df_world_bank = self.df_world_bank.drop(columns=cols_to_drop)
            
            # Handle missing values via interpolation + ffill/bfill
            numeric_cols = [col for col in self.df_world_bank.columns if col not in ['country', 'year']]
            self.df_world_bank = self.df_world_bank.sort_values(['country', 'year'])
            
            # Count records with NaN before imputation
            nan_before = self.df_world_bank[numeric_cols].isnull().any(axis=1).sum()
            
            for col in numeric_cols:
                self.df_world_bank[col] = (
                    self.df_world_bank.groupby('country')[col]
                    .transform(lambda group: group.interpolate(method='linear', limit_direction='both').ffill().bfill())
                )
            
            # Count records with NaN after imputation
            nan_after = self.df_world_bank[numeric_cols].isnull().any(axis=1).sum()
            wb_modified_rows = nan_before - nan_after
            
            # Justification in df_hdi:
            # Since hdi data only has data through 2023, we generate 2024 values
            # using linear extrapolation from the trend of previous years
            rows_2024 = []

            # Find countries that do NOT already have a 2024 row
            countries_with_2024 = set(self.df_hdi.loc[self.df_hdi['year'] == 2024, 'country'])
            all_countries = set(self.df_hdi['country'].unique())
            countries_missing_2024 = all_countries - countries_with_2024

            for country in countries_missing_2024:
                country_data = self.df_hdi[self.df_hdi['country'] == country].sort_values('year')
                
                # Create 2024 row with extrapolated values
                row_2024 = {'country': country, 'year': 2024}
                
                for metric in hdi_metrics:
                    if metric in country_data.columns:
                        # Get last 3 years of data
                        tail_data = country_data[metric].tail(3).values
                        # Filter to non-NaN values
                        valid_values = tail_data[~pd.isna(tail_data)]
                        
                        if len(valid_values) >= 2:
                            # Linear extrapolation using slope from last available values
                            slope = valid_values[-1] - valid_values[-2]
                            extrapolated_value = valid_values[-1] + slope
                        elif len(valid_values) == 1:
                            # Forward fill if only one recent year has data
                            extrapolated_value = valid_values[0]
                        else:
                            # No recent data available
                            extrapolated_value = pd.NA

                        # Enforce known value constraints:
                        # - HDI and GII are strictly between 0 and 1
                        # - MYS and MYS_f/MYS_m are >= 0
                        if pd.notna(extrapolated_value):
                            if metric in {'hdi', 'gii', 'hdi_f'}:
                                extrapolated_value = max(0.0, min(1.0, float(extrapolated_value)))
                            elif metric in {'mys', 'mys_f', 'mys_m'}:
                                extrapolated_value = max(0.0, float(extrapolated_value))
                            else:
                                # keep as float for other metrics
                                extrapolated_value = float(extrapolated_value)

                        row_2024[metric] = extrapolated_value
                
                rows_2024.append(row_2024)

            # Append 2024 rows to df_hdi
            if rows_2024:
                self.df_hdi = pd.concat(
                    [self.df_hdi, pd.DataFrame(rows_2024)],
                    ignore_index=True
                )

            # Post-processing safeguard: enforce bounds on HDI/GII and non-negative MYS
            for col in ['hdi', 'gii', 'hdi_f']:
                if col in self.df_hdi.columns:
                    self.df_hdi[col] = self.df_hdi[col].clip(lower=0.0, upper=1.0)

            for col in ['mys', 'mys_f', 'mys_m']:
                if col in self.df_hdi.columns:
                    self.df_hdi[col] = self.df_hdi[col].clip(lower=0.0)

            # === Data Type Corrections ===
            # World Bank: year to int, numericals to float
            if 'year' in self.df_world_bank.columns:
                self.df_world_bank['year'] = self.df_world_bank['year'].astype(str).str.replace('YR', '', regex=False).astype(int)
                for col in self.df_world_bank.columns:
                    if col not in ['country', 'year']:
                        if not pd.api.types.is_float_dtype(self.df_world_bank[col]):
                            self.df_world_bank[col] = pd.to_numeric(self.df_world_bank[col], errors='coerce')
            
            # REST: area and population to float/int
            if 'area' in self.df_rest.columns:
                if not pd.api.types.is_float_dtype(self.df_rest['area']):
                    self.df_rest['area'] = pd.to_numeric(self.df_rest['area'], errors='coerce')
            if 'population' in self.df_rest.columns:
                if not pd.api.types.is_integer_dtype(self.df_rest['population']):
                    self.df_rest['population'] = pd.to_numeric(self.df_rest['population'], errors='coerce').astype('Int64')
            
            # HDI: year to int, numericals to float
            if 'year' in self.df_hdi.columns:
                if not pd.api.types.is_integer_dtype(self.df_hdi['year']):
                    self.df_hdi['year'] = self.df_hdi['year'].astype(int)
            for col in ['hdi', 'mys', 'gdi', 'hdi_f', 'mys_f', 'mys_m', 'gii']:
                if col in self.df_hdi.columns:
                    if not pd.api.types.is_float_dtype(self.df_hdi[col]):
                        self.df_hdi[col] = pd.to_numeric(self.df_hdi[col], errors='coerce')
            
            # === Standardize country names across datasets ===
            # Apply country name mappings
            iso3_to_common = ISO3_TO_COMMON
            official_to_common = OFFICIAL_TO_COMMON
            self.df_world_bank['country'] = self.df_world_bank['country'].map(iso3_to_common)
            self.df_hdi['country'] = self.df_hdi['country'].map(official_to_common)

            # Record metrics
            self.metrics.records_dropped += wb_dropped_rows
            self.metrics.records_modified += wb_modified_rows
            
            self.logger.info("Task 2.1 complete: Loaded and cleaned data")
            return True
        
        except Exception as e:
            self.logger.error("Task 2.1 failed: %s", e, exc_info=True)
            return False
    
    def task_2_2_integrate(self) -> bool:
        """Integrate data from multiple sources.
        
        Merges World Bank and UNDP HDI data on country and year, then enriches
        with geographic data from REST Countries (left join to preserve all
        records from integrated WB+HDI data).
        
        Returns:
            bool: True if integration succeeded, False on any error.
        """
        try:
            # Merge World Bank and HDI on country and year
            self.df_integrated = pd.merge(
                self.df_world_bank,
                self.df_hdi,
                on=['country', 'year'],
                how='outer'
            )
            
            # Merge REST Countries data (enriched with geographical context)
            # Using left merge to preserve all world_bank + hdi records
            self.df_integrated = pd.merge(
                self.df_integrated,
                self.df_rest,
                on='country',
                how='left'
            )
            
            self.logger.info("Task 2.2 complete: Integrated data - %d rows x %d columns",
                            len(self.df_integrated), len(self.df_integrated.columns))
            return True
            
        except Exception as e:
            self.logger.error("Task 2.2 failed: %s", e, exc_info=True)
            return False
    
    def task_2_3_quality_checks(self) -> bool:
        """Validate data quality using Great Expectations.
        
        Executes 5 data quality rules:
        1. country and year must not be null
        2. All columns have correct data types
        3. region values are valid
        4. Row count is within expected range
        5. country+year combinations are unique
        
        Returns:
            bool: True if all quality checks passed, False if any rule failed.
        """
        try:
            self.logger.info("Task 2.3: Starting data quality checks")

            # GX context for in-memory pandas dataframe validation
            context = gx.get_context()

            datasource_name = "phase2_pandas_datasource"
            asset_name = "integrated_dataframe_asset"
            batch_definition_name = "integrated_dataframe_batch"

            # Reuse GX objects if they already exist in the session/context
            try:
                data_source = context.data_sources.get(datasource_name)
            except Exception:
                data_source = context.data_sources.add_pandas(name=datasource_name)

            try:
                data_asset = data_source.get_asset(asset_name)
            except Exception:
                data_asset = data_source.add_dataframe_asset(name=asset_name)

            try:
                batch_definition = data_asset.get_batch_definition(batch_definition_name)
            except Exception:
                batch_definition = data_asset.add_batch_definition_whole_dataframe(batch_definition_name)

            batch = batch_definition.get_batch(
                batch_parameters={"dataframe": self.df_integrated}
            )

            # Reasonable row-count range: 20 countries x roughly 15 years ~= 300 rows
            min_rows = MIN_EXPECTED_ROWS
            max_rows = MAX_EXPECTED_ROWS

            valid_regions = VALID_WORLD_REGIONS

            # -------------------------------
            # Group expectations into 5 rules
            # -------------------------------
            rules = []

            # Rule 1: country and year must not be null
            rules.append((
                "country and year must not be null",
                [
                    gxe.ExpectColumnValuesToNotBeNull(column="country"),
                    gxe.ExpectColumnValuesToNotBeNull(column="year"),
                ]
            ))

            # Rule 2: all datatype checks count as ONE validation rule
            type_expectations = []

            int_columns = {"year", "population"}
            for col in int_columns:
                if col in self.df_integrated.columns:
                    type_expectations.append(
                        gxe.ExpectColumnValuesToBeOfType(column=col, type_="int64")
                    )

            excluded_columns = {"country", "year", "capital", "region", "subregion", "population"}
            float_columns = [
                col for col in self.df_integrated.columns
                if col not in excluded_columns
            ]
            for col in float_columns:
                type_expectations.append(
                    gxe.ExpectColumnValuesToBeOfType(column=col, type_="float64")
                )

            rules.append((
                "all datatype validations",
                type_expectations
            ))

            # Rule 3: region must be valid
            rules.append((
                "region must be valid",
                [
                    gxe.ExpectColumnValuesToBeInSet(column="region", value_set=valid_regions)
                ]
            ))

            # Rule 4: row count should stay within a reasonable range
            rules.append((
                "row count should stay within a reasonable range",
                [
                    gxe.ExpectTableRowCountToBeBetween(min_value=min_rows, max_value=max_rows)
                ]
            ))

            # Rule 5: enforce country + year uniqueness
            rules.append((
                "enforce country + year uniqueness",
                [
                    gxe.ExpectCompoundColumnsToBeUnique(column_list=["country", "year"])
                ]
            ))

            failed_rules = []
            passed_rules = 0

            for rule_name, expectation_list in rules:
                rule_failed_expectations = []

                for expectation in expectation_list:
                    result = batch.validate(expectation)
                    if not result.success:
                        rule_failed_expectations.append(expectation.__class__.__name__)

                if rule_failed_expectations:
                    failed_rules.append(
                        f"{rule_name} ({', '.join(rule_failed_expectations)})"
                    )
                    self.logger.error("FAILED RULE: %s", rule_name)
                else:
                    passed_rules += 1
                    self.logger.info("PASSED RULE: %s", rule_name)

            total_checks = len(rules)
            self.metrics.data_quality_score = passed_rules / total_checks if total_checks else 0.0

            if failed_rules:
                failure_message = (
                    f"Task 2.3 failed: {len(failed_rules)} data rule(s) failed -> "
                    f"{'; '.join(failed_rules)}"
                )
                self.logger.error(failure_message)
                return False

            self.logger.info(
                "Task 2.3 complete: All %d data quality rules passed (score: %.2f%%)",
                total_checks,
                self.metrics.data_quality_score * 100
            )
            return True

        except Exception as e:
            self.logger.error("Task 2.3 failed: %s", e, exc_info=True)
            return False
    
    def task_2_4_save(self) -> bool:
        """Save processed data as Parquet file.
        
        Writes the integrated and validated DataFrame to a Parquet file
        for consumption by Phase 3 (Load).
        
        Returns:
            bool: True if save succeeded, False if any error occurred.
        """
        try:
            # Create processed directory if it doesn't exist
            PARQUET_FILE_PATH.parent.mkdir(parents=True, exist_ok=True)
            
            # Save the final integrated DataFrame as Parquet
            self.df_integrated.to_parquet(PARQUET_FILE_PATH, index=False)
            
            self.logger.info("Task 2.4 complete: Saved integrated data as Parquet")
            return True
        
        except Exception as e:
            self.logger.error("Task 2.4 failed: %s", e, exc_info=True)
            return False
    
    def _log_metrics(self) -> None:
        """Log all captured metrics"""
        self.logger.info("=" * 70)
        self.logger.info("TRANSFORMATION METRICS SUMMARY")
        self.logger.info("=" * 70)
        self.logger.info("Transformation Latency: %.2f seconds", self.metrics.transformation_latency)
        self.logger.info("Data Quality Score: %.2f%%", self.metrics.data_quality_score * 100)
        self.logger.info("Records Dropped: %d", self.metrics.records_dropped)
        self.logger.info("Records Modified: %d", self.metrics.records_modified)
        self.logger.info("=" * 70)
    
    def run(self) -> tuple[bool, TransformMetrics]:
        """Execute all transformation tasks sequentially.
        
        Runs tasks 2.1 → 2.2 → 2.3 → 2.4 in order. Stops and returns False
        immediately if any task fails.
        
        Returns:
            tuple[bool, TransformMetrics]: (success status, collected metrics)
        """
        """Execute all transformation tasks in sequence. Stops immediately if any task fails."""
        overall_start = datetime.now(timezone.utc)
        
        try:
            self.logger.info("Starting Phase 2: Data Transform")
            
            tasks = [
                self.task_2_1_load_and_clean,
                self.task_2_2_integrate,
                self.task_2_3_quality_checks,
                self.task_2_4_save,
            ]
            
            for task in tasks:
                if not task():
                    overall_duration = (datetime.now(timezone.utc) - overall_start).total_seconds()
                    self.metrics.transformation_latency = overall_duration
                    self._log_metrics()
                    return False, self.metrics
            
            overall_duration = (datetime.now(timezone.utc) - overall_start).total_seconds()
            self.metrics.transformation_latency = overall_duration
            self.logger.info("Phase 2 success: Transformation completed")
            self._log_metrics()
            return True, self.metrics
        
        except Exception as e:
            overall_duration = (datetime.now(timezone.utc) - overall_start).total_seconds()
            self.metrics.transformation_latency = overall_duration
            self.logger.error("Phase 2 failed with exception: %s", e, exc_info=True)
            self._log_metrics()
            return False, self.metrics


def transform_data() -> bool:
    """Execute Phase 2: Data Transform pipeline.
    
    Orchestrates the complete transformation workflow:
    1. Load and clean data from three sources
    2. Integrate data from multiple sources
    3. Run data quality checks
    4. Save to Parquet
    
    Generates metrics log file for auditing.
    
    Returns:
        bool: True if all tasks succeeded, False if any task failed.
    """
    transformer = DataTransformer()
    success, metrics = transformer.run()
    
    # Generate metrics log file
    log_path = Path('phase2/transform_metrics.log')
    with log_path.open('w', encoding='utf-8') as f:
        f.write(f"{datetime.now(timezone.utc)} - TRANSFORMATION METRICS SUMMARY\n")
        f.write("=" * 70 + "\n")
        f.write(f"Transformation Latency: {metrics.transformation_latency:.2f} seconds\n")
        f.write(f"Data Quality Score: {metrics.data_quality_score:.2%}\n")
        f.write(f"Records Dropped: {metrics.records_dropped}\n")
        f.write(f"Records Modified: {metrics.records_modified}\n")
        f.write("=" * 70 + "\n")
    
    return success
