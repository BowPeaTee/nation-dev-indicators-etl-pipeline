"""
Project-wide constants shared across pipeline phases.
"""
from pathlib import Path

# ---------------------------------------------------------------------------
# File paths
# ---------------------------------------------------------------------------
RAW_WB_CSV   = Path("data/raw/world_bank/world_bank_data.csv")
RAW_REST_JSON = Path("data/raw/rest_countries/rest_countries_data.json")
RAW_HDI_CSV  = Path("data/raw/hdi/HDR25_Composite_indices_complete_time_series.csv")
PARQUET_FILE_PATH = Path("data/processed/integrated_data.parquet")
DB_PATH      = Path("data/db/warehouse.duckdb")

# ---------------------------------------------------------------------------
# Phase 1 parameters
# ---------------------------------------------------------------------------
# World Bank Extraction
# Year range (inclusive: 2010 – 2024)
YEAR_START = 2010
YEAR_END   = 2025   # exclusive (used in range())

# Indicators to fetch from db=16 (Health, Nutrition, Population)
INDICATORS_DB16 = {
    "SE.ADT.LITR.FE.ZS": "Literacy rate, adult female (% of females ages 15 and above)",
    "SE.ADT.LITR.MA.ZS": "Literacy rate, adult male (% of males ages 15 and above)",
    "SL.TLF.TOTL.FE.ZS": "Labor force, female (% of total labor force)",
    "SE.XPD.TOTL.GD.ZS": "Government expenditure on education, total (% of GDP)",
    "SE.ADT.1524.LT.FM.ZS": "Literacy rate, youth (ages 15-24), gender parity index (GPI)",
    "SH.XPD.CHEX.GD.ZS": "Current health expenditure (% of GDP)",
    "SH.XPD.CHEX.PC.CD": "Current health expenditure per capita (current US$)",
    "SH.XPD.OOPC.CH.ZS": "Out-of-pocket expenditure (% of current health expenditure)",
    "SH.XPD.OOPC.PC.CD": "Out-of-pocket expenditure per capita (current US$)",
    "SH.STA.DIAB.ZS": "Diabetes prevalence (% of population ages 20 to 79)",
    "SH.HTN.PREV.ZS": "Prevalence of hypertension (% of adults ages 30-79)",
    "SH.STA.OWAD.ZS": "Prevalence of overweight (% of adults)",
    "SP.DYN.CBRT.IN": "Birth rate, crude (per 1,000 people)",
    "SP.DYN.CDRT.IN": "Death rate, crude (per 1,000 people)",
    "SP.DYN.LE00.FE.IN": "Life expectancy at birth, female (years)",
    "SP.DYN.LE00.MA.IN": "Life expectancy at birth, male (years)",
    "SP.DYN.LE00.IN": "Life expectancy at birth, total (years)",
    "SP.DYN.IMRT.MA.IN": "Mortality rate, infant, male (per 1,000 live births)",
    "SP.DYN.IMRT.FE.IN": "Mortality rate, infant, female (per 1,000 live births)",
    "SP.DYN.IMRT.IN": "Mortality rate, infant (per 1,000 live births)",
    "SP.POP.GROW": "Population growth (annual %)",
    "SP.POP.TOTL.FE.ZS": "Population, female (% of total population)",
    "SP.POP.TOTL.MA.ZS": "Population, male (% of total population)",
    "NY.GNP.PCAP.CD": "GNI per capita, Atlas method (current US$)",
    "SL.TLF.TOTL.IN": "Labor force, total"
}

# GDP indicators to fetch from db=2 (World Development Indicators)
GDP_INDICATORS_DB2 = {
    "NY.GDP.MKTP.CD": "GDP annual (Current US$)",
    "NY.GDP.MKTP.KD.ZG": "GDP Growth (Annual %)",
    "NY.GDP.PCAP.CD": "GDP per capita (Current US$)",
    "NY.GDP.PCAP.KD.ZG": "GDP Growth Per Capita (Annual %)"
}

# REST Countries API
REST_URL = "https://restcountries.com/v3.1/all?fields=name,area,capital,region,subregion,population"
    
# HDI CSV URL
HDI_URL = "https://hdr.undp.org/sites/default/files/2025_HDR/HDR25_Composite_indices_complete_time_series.csv"

# Request/Retry Configuration
REQUEST_TIMEOUT_SECONDS = 60  # HTTP request timeout
WORLD_BANK_ATTEMPT_TIMEOUT_SECONDS = 60  # World Bank API timeout
RETRY_MAX_ATTEMPTS = 3  # Number of retries for transient failures
RETRY_BACKOFF_FACTOR = 2.0  # Exponential backoff multiplier
RETRY_STATUS_CODES = (408, 425, 429, 500, 502, 503, 504, 507)  # HTTP codes to retry on

# ---------------------------------------------------------------------------
# Phase 2
# Country list  (ISO3 codes, common names, HDI official names, and mappings)
# ---------------------------------------------------------------------------
COUNTRIES_ISO3 = [
    "AUS", "BRA", "CAN", "CHN", "FRA", "DEU", "IND", "IDN", "ITA", "ISR",
    "JPN", "MEX", "NLD", "RUS", "SAU", "ESP", "KOR", "CHE", "USA", "GBR",
]

# ISO3 → common name (used when standardising World Bank output)
ISO3_TO_COMMON: dict[str, str] = {
    "AUS": "Australia",   "BRA": "Brazil",        "CAN": "Canada",
    "CHN": "China",       "FRA": "France",         "DEU": "Germany",
    "IND": "India",       "IDN": "Indonesia",      "ITA": "Italy",
    "ISR": "Israel",      "JPN": "Japan",          "MEX": "Mexico",
    "NLD": "Netherlands", "RUS": "Russia",         "SAU": "Saudi Arabia",
    "ESP": "Spain",       "KOR": "South Korea",    "CHE": "Switzerland",
    "USA": "United States", "GBR": "United Kingdom",
}

# HDI official name → common name (used when standardising HDI output)
OFFICIAL_TO_COMMON: dict[str, str] = {
    "Australia": "Australia",         "Brazil": "Brazil",
    "Canada": "Canada",               "China": "China",
    "France": "France",               "Germany": "Germany",
    "India": "India",                 "Indonesia": "Indonesia",
    "Italy": "Italy",                 "Israel": "Israel",
    "Japan": "Japan",                 "Mexico": "Mexico",
    "Netherlands": "Netherlands",     "Russian Federation": "Russia",
    "Saudi Arabia": "Saudi Arabia",   "Spain": "Spain",
    "Korea (Republic of)": "South Korea", "Switzerland": "Switzerland",
    "United States": "United States", "United Kingdom": "United Kingdom",
}

# Common names (for REST Countries filtering)
COUNTRIES_COMMON = list(ISO3_TO_COMMON.values())

# HDI official names (for HDI filtering)
COUNTRIES_HDI_OFFICIAL = list(OFFICIAL_TO_COMMON.keys())

# Data Quality Thresholds
MISSING_VALUE_THRESHOLD = 0.5  # Drop columns with >50% missing values
MIN_EXPECTED_ROWS = 250  # Expected ~20 countries × 15 years (±16.6% tolerance)
MAX_EXPECTED_ROWS = 350  # Expected ~20 countries × 15 years (±16.6% tolerance)
VALID_WORLD_REGIONS = {"Africa", "Americas", "Asia", "Europe", "Oceania"}

# ---------------------------------------------------------------------------
# Phase 3 parameters
# ---------------------------------------------------------------------------

# Mapping actual Parquet column names to the clean schema names in the DuckDB warehouse:
COLUMN_MAPPING: dict[str, str] = {
    'country': 'country_name',
    'year': 'year',
    'capital': 'capital',
    'region': 'region',
    'subregion': 'subregion',
    'area': 'area',
    'population': 'population',
    'Population, female (% of total population)': 'population_female_pct',
    'Population, male (% of total population)': 'population_male_pct',
    'Population growth (annual %)': 'population_growth_annual_pct',
    'Birth rate, crude (per 1,000 people)': 'birth_rate_crude',
    'Death rate, crude (per 1,000 people)': 'death_rate_crude',
    'GDP annual (Current US$)': 'gdp_annual_usd',
    'GDP Growth (Annual %)': 'gdp_growth_annual_pct',
    'GDP per capita (Current US$)': 'gdp_per_capita_usd',
    'GDP Growth Per Capita (Annual %)': 'gdp_growth_per_capita_pct',
    'GNI per capita, Atlas method (current US$)': 'gni_per_capita_atlas_usd',
    'Labor force, total': 'labor_force_total',
    'Labor force, female (% of total labor force)': 'labor_force_female_pct',
    'Life expectancy at birth, total (years)': 'life_expectancy_total',
    'Life expectancy at birth, female (years)': 'life_expectancy_female',
    'Life expectancy at birth, male (years)': 'life_expectancy_male',
    'Mortality rate, infant (per 1,000 live births)': 'infant_mortality_rate_total',
    'Mortality rate, infant, female (per 1,000 live births)': 'infant_mortality_rate_female',
    'Mortality rate, infant, male (per 1,000 live births)': 'infant_mortality_rate_male',
    'Current health expenditure (% of GDP)': 'health_expenditure_pct_gdp',
    'Current health expenditure per capita (current US$)': 'health_expenditure_per_capita_usd',
    'Out-of-pocket expenditure (% of current health expenditure)': 'out_of_pocket_expenditure_pct',
    'Out-of-pocket expenditure per capita (current US$)': 'out_of_pocket_expenditure_per_capita_usd',
    'Prevalence of hypertension (% of adults ages 30-79)': 'hypertension_prevalence_pct',
    'Prevalence of overweight (% of adults)': 'overweight_prevalence_pct',
    'hdi': 'hdi_score',
    'hdi_f': 'hdi_f_score',
    'gdi': 'gdi_score',
    'gii': 'gii_score',
    'mys': 'mys_score',
    'mys_f': 'mys_f_score',
    'mys_m': 'mys_m_score',
    'Government expenditure on education, total (% of GDP)': 'education_expenditure_pct_gdp'
}