import pytest


@pytest.fixture
def cfg():
    """Minimal downloader config with politeness delays zeroed for tests."""
    return {
        "api": {
            "base_url": "https://gateway.example/open-data",
            "consumer_id_scrape_url": "https://example/open-data-page",
            "consumer_id_fallback": "FALLBACK-ID",
            "page_size": 1000,
            "request_timeout_s": 5,
            "politeness": {
                "min_delay_s": 0,
                "jitter_s": 0,
                "max_retries": 2,
                "backoff_base_s": 0,
            },
        },
        "datasets": {
            "transactions": {
                "endpoint": "transactions",
                "params": {
                    "P_GROUP_ID": "",
                    "P_IS_OFFPLAN": "",
                    "P_IS_FREE_HOLD": "",
                    "P_AREA_ID": "",
                    "P_USAGE_ID": "",
                    "P_PROP_TYPE_ID": "",
                },
            },
        },
        "paths": {
            "extracts_dir": "data/source_extracts",
            "control_dir": "data/control",
        },
        "lookback_days": 7,
    }
