import pandas as pd
import requests
from io import StringIO
from utils.gcloud_helpers import retrieve_secret_manager_secret_value
import json
import os
from datetime import datetime as dt
import datetime
import logging
import re

FRESH_SERVICE_TABLE_NAME = "freshservice-analytics-export"


def request_fresh_service(vault_project_id):
    logging.info("requesting FreshService API")
    # basic
    source_url = retrieve_secret_manager_secret_value(
        vault_project_id, "freshservice_api_endpoint"
    )
    responses = requests.get(
        source_url,
        headers={"Content-Type": "application/json"},
        verify=False,
        auth=(
            retrieve_secret_manager_secret_value(
                vault_project_id, "freshservice-api-key"
            ),
            "X",
        ),
    )
    return StringIO(responses.text), source_url


def process_and_store(fresh_service_response, src_url, project_id):
    logging.info("processing response from FreshService API")
    now = dt.now(datetime.timezone.utc)
    with open("config/api_schema.json", "r") as file:
        # schema reason: Columns (15,37,38,46) have mixed types. Specify dtype option on import or set low_memory=False - warning by default
        types_dict = json.load(file)

    bucket_name = f"{project_id}-fresh-service"

    df = pd.read_csv(fresh_service_response, dtype=types_dict, sep=",", quotechar='"')
    df.columns = [  # NOTE: for No. of it will rename it to no__ due to space and a dot
        re.sub(r"[^a-zA-Z0-9_]", "_", col).lower()
        if re.match(r"^[a-zA-Z_]", col)
        else "_" + re.sub(r"[^a-zA-Z0-9_]", "_", col).lower()
        for col in df.columns
    ]

    now_pd = pd.to_datetime(now)

    df["_metadata_gbq_timestamp"] = now_pd
    df["_metadata_src_name"] = src_url  # source URL from where the data was requested
    
    logging.info(f"writing data to BigQuery")
    df.to_gbq(
        destination_table="freshservice_analytics.freshservice_data",
        project_id=project_id,
        if_exists="replace",  # Replace the entire table each time
        table_schema=None,  # Auto-detect schema
    )


def request_and_store():
    logging.info("retrieving environment variables")
    GCP_PROJECT_ID = os.environ["GCP_PROJECT_ID"]

    fresh_service_response, src_url = request_fresh_service(GCP_PROJECT_ID)
    process_and_store(fresh_service_response, src_url, GCP_PROJECT_ID)
