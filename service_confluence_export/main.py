"""
Confluence Export Service - Cloud Functions Gen2
Exports Confluence pages to Cloud Storage and stores metadata in BigQuery
"""

import os
import logging
from datetime import datetime, timezone
from typing import Any, Optional
import re
from urllib.parse import urlparse, urlunparse
import hashlib

import functions_framework
from atlassian import Confluence
from markdownify import markdownify as md
from bs4 import BeautifulSoup
from google.cloud import storage, bigquery
from google.api_core.exceptions import NotFound
from utils.gcloud_helpers import retrieve_secret_manager_secret_value

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration from environment variables
PROJECT_ID = os.environ.get('GCP_PROJECT_ID', 'kg-it-support-fresh-auto-stg')
BUCKET_NAME = os.environ.get('CONFLUENCE_BUCKET', 'confluence-exports-stg')
DATASET_ID = os.environ.get('BQ_DATASET', 'confluence_data')
TABLE_ID = os.environ.get('BQ_TABLE', 'page_exports')
BQ_LOCATION = os.environ.get('BQ_LOCATION', 'EU')
SERVICE_VERSION = os.environ.get('SERVICE_VERSION', 'unknown')

_BQ_CLIENT = None
_BQ_READY = False


def utc_now_rfc3339() -> str:
    """Return an RFC3339 UTC timestamp string (BigQuery TIMESTAMP friendly)."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def utc_now() -> datetime:
    """Return a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def _parse_timestamp(value: Any) -> Optional[datetime]:
    """Parse RFC3339/ISO timestamps (supports trailing 'Z')."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def sanitize_secret_text(value: str) -> str:
    """Strip BOM/zero-width chars and surrounding whitespace from secrets."""
    if value is None:
        return ""
    cleaned = (value or "").strip()
    cleaned = (
        cleaned.replace("\ufeff", "")
        .replace("\u200b", "")
        .replace("\u200c", "")
        .replace("\u200d", "")
        .replace("\u200e", "")
        .replace("\u200f", "")
    ).strip()
    return cleaned


def normalize_confluence_base_url(url: str) -> str:
    """Ensure the Confluence base URL includes /wiki for Atlassian Cloud."""
    raw = (url or "").strip()
    # Secrets sometimes get stored with a UTF-8 BOM or zero-width chars; strip them.
    raw = (
        raw.replace("\ufeff", "")
        .replace("\u200b", "")
        .replace("\u200c", "")
        .replace("\u200d", "")
        .replace("\u200e", "")
        .replace("\u200f", "")
    ).strip()

    # If someone pasted extra text before the URL, keep only the first http(s) URL.
    match = re.search(r"https?://", raw, flags=re.IGNORECASE)
    if match and match.start() != 0:
        raw = raw[match.start():].strip()

    # Avoid accidental double-scheme like "https://https://..." (often caused by hidden BOM)
    lowered = raw.lower()
    if lowered.startswith("https://https://"):
        raw = "https://" + raw[len("https://https://"):]
    elif lowered.startswith("http://http://"):
        raw = "http://" + raw[len("http://http://"):]
    elif lowered.startswith("https://http://"):
        raw = "http://" + raw[len("https://http://"):]
    elif lowered.startswith("http://https://"):
        raw = "https://" + raw[len("http://https://"):]

    parsed = urlparse(raw)
    if not parsed.scheme:
        # Allow storing URLs without scheme (defensive)
        parsed = urlparse(f"https://{raw}")

    path = (parsed.path or "").rstrip("/")
    # Atlassian Cloud Confluence REST lives under /wiki/rest/api
    if path == "":
        path = "/wiki"
    elif path == "/wiki":
        pass
    elif path.endswith("/wiki"):
        pass
    else:
        # If user stored "https://<site>.atlassian.net/" or some other base, force /wiki
        path = "/wiki"

    return urlunparse((parsed.scheme, parsed.netloc, path, "", "", ""))


def get_bq_client() -> bigquery.Client:
    global _BQ_CLIENT
    if _BQ_CLIENT is None:
        _BQ_CLIENT = bigquery.Client(project=PROJECT_ID)
    return _BQ_CLIENT


def ensure_bigquery_resources() -> None:
    """Ensure dataset/table exist (Terraform normally creates them; this is a safety net)."""
    global _BQ_READY
    if _BQ_READY:
        return

    client = get_bq_client()
    dataset_ref = bigquery.Dataset(f"{PROJECT_ID}.{DATASET_ID}")
    dataset_ref.location = BQ_LOCATION

    try:
        client.get_dataset(dataset_ref)
    except NotFound:
        logger.warning(f"BigQuery dataset not found; creating: {PROJECT_ID}.{DATASET_ID} (location={BQ_LOCATION})")
        client.create_dataset(dataset_ref)

    table_ref = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}"
    try:
        table = client.get_table(table_ref)
    except NotFound:
        logger.warning(f"BigQuery table not found; creating: {table_ref}")
        table = bigquery.Table(table_ref, schema=_desired_page_exports_schema())
        client.create_table(table)
    else:
        _ensure_table_has_columns(client, table, _desired_page_exports_schema())

    _BQ_READY = True


def _desired_page_exports_schema() -> list[bigquery.SchemaField]:
    """The page_exports table schema expected by this service."""
    return [
        bigquery.SchemaField("page_id", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("space_key", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("title", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("version", "INTEGER", mode="REQUIRED"),
        bigquery.SchemaField("page_url", "STRING", mode="NULLABLE"),
        bigquery.SchemaField("body_markdown", "STRING", mode="NULLABLE"),
        bigquery.SchemaField("body_text", "STRING", mode="NULLABLE"),
        bigquery.SchemaField("content_hash", "STRING", mode="NULLABLE"),
        bigquery.SchemaField("last_modified", "TIMESTAMP", mode="NULLABLE"),
        bigquery.SchemaField("gcs_uri", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("export_timestamp", "TIMESTAMP", mode="REQUIRED"),
        bigquery.SchemaField("content_length", "INTEGER", mode="NULLABLE"),
        bigquery.SchemaField("updated_fields", "STRING", mode="NULLABLE"),
    ]


def _ensure_table_has_columns(
    client: bigquery.Client,
    table: bigquery.Table,
    desired_schema: list[bigquery.SchemaField],
) -> None:
    """Add missing nullable columns to an existing BigQuery table (non-destructive)."""
    existing = {field.name: field for field in table.schema}
    missing: list[bigquery.SchemaField] = []
    for desired in desired_schema:
        if desired.name in existing:
            continue
        # Only add as NULLABLE to avoid schema incompatibility with existing data.
        missing.append(bigquery.SchemaField(desired.name, desired.field_type, mode="NULLABLE"))

    if not missing:
        return

    logger.warning(
        "BigQuery table missing %d columns; adding: %s",
        len(missing),
        ", ".join([m.name for m in missing]),
    )
    table.schema = list(table.schema) + missing
    client.update_table(table, ["schema"])


def _compute_sha256(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _html_to_text(html: str) -> str:
    """Convert HTML to plain text suitable for embedding."""
    soup = BeautifulSoup(html or "", "html.parser")
    text = soup.get_text("\n")
    # Normalize whitespace and drop empty lines
    lines = [ln.strip() for ln in (text or "").splitlines()]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines)


def _build_page_url(confluence: Confluence, page: dict) -> Optional[str]:
    links = (page or {}).get("_links") or {}
    webui = links.get("webui") or links.get("tinyui")
    base = links.get("base")

    if base and webui:
        return f"{base}{webui}"

    # Fallback: confluence.url is usually like https://<tenant>.atlassian.net/wiki
    base_url = getattr(confluence, "url", None)
    if base_url and webui:
        base_url = str(base_url).rstrip("/")
        if str(webui).startswith("/"):
            return f"{base_url}{webui}"
        return f"{base_url}/{webui}"

    return None


def _fetch_existing_export_row(client: bigquery.Client, page_id: str) -> Optional[dict]:
    table_ref = f"`{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}`"
    query = f"""
    SELECT
      page_id,
      space_key,
      title,
      version,
      page_url,
      content_hash,
      gcs_uri,
      export_timestamp
    FROM {table_ref}
    WHERE page_id = @page_id
    ORDER BY export_timestamp DESC
    LIMIT 1
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("page_id", "STRING", page_id)]
    )
    rows = list(client.query(query, job_config=job_config).result())
    if not rows:
        return None
    row = rows[0]
    result = {
        "page_id": row.page_id,
        "space_key": row.space_key,
        "title": row.title,
        "version": row.version,
        "page_url": getattr(row, "page_url", None),
        "content_hash": getattr(row, "content_hash", None),
        "gcs_uri": row.gcs_uri,
        "export_timestamp": (
            row.export_timestamp.isoformat() if getattr(row, "export_timestamp", None) else None
        ),
    }
    return result


def upsert_page_export_to_bigquery(page_data: dict) -> None:
    """Upsert a page export row keyed by page_id."""
    ensure_bigquery_resources()
    client = get_bq_client()
    table_ref = f"`{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}`"

    query = f"""
    MERGE {table_ref} T
    USING (
      SELECT
        @page_id AS page_id,
        @space_key AS space_key,
        @title AS title,
        @version AS version,
        @page_url AS page_url,
        @body_markdown AS body_markdown,
        @body_text AS body_text,
        @content_hash AS content_hash,
        @last_modified AS last_modified,
        @gcs_uri AS gcs_uri,
        @export_timestamp AS export_timestamp,
        @content_length AS content_length,
        @updated_fields AS updated_fields
    ) S
    ON T.page_id = S.page_id
    WHEN MATCHED THEN
      UPDATE SET
        space_key = S.space_key,
        title = S.title,
        version = S.version,
        page_url = S.page_url,
        body_markdown = S.body_markdown,
        body_text = S.body_text,
        content_hash = S.content_hash,
        last_modified = S.last_modified,
        gcs_uri = S.gcs_uri,
        export_timestamp = S.export_timestamp,
        content_length = S.content_length,
        updated_fields = S.updated_fields
    WHEN NOT MATCHED THEN
      INSERT (
        page_id,
        space_key,
        title,
        version,
        page_url,
        body_markdown,
        body_text,
        content_hash,
        last_modified,
        gcs_uri,
        export_timestamp,
        content_length,
        updated_fields
      )
      VALUES (
        S.page_id,
        S.space_key,
        S.title,
        S.version,
        S.page_url,
        S.body_markdown,
        S.body_text,
        S.content_hash,
        S.last_modified,
        S.gcs_uri,
        S.export_timestamp,
        S.content_length,
        S.updated_fields
      )
    """

    params = [
        bigquery.ScalarQueryParameter("page_id", "STRING", page_data.get("page_id")),
        bigquery.ScalarQueryParameter("space_key", "STRING", page_data.get("space_key")),
        bigquery.ScalarQueryParameter("title", "STRING", page_data.get("title")),
        bigquery.ScalarQueryParameter("version", "INT64", page_data.get("version")),
        bigquery.ScalarQueryParameter("page_url", "STRING", page_data.get("page_url")),
        bigquery.ScalarQueryParameter("body_markdown", "STRING", page_data.get("body_markdown")),
        bigquery.ScalarQueryParameter("body_text", "STRING", page_data.get("body_text")),
        bigquery.ScalarQueryParameter("content_hash", "STRING", page_data.get("content_hash")),
        bigquery.ScalarQueryParameter("last_modified", "TIMESTAMP", page_data.get("last_modified")),
        bigquery.ScalarQueryParameter("gcs_uri", "STRING", page_data.get("gcs_uri")),
        bigquery.ScalarQueryParameter("export_timestamp", "TIMESTAMP", page_data.get("export_timestamp")),
        bigquery.ScalarQueryParameter("content_length", "INT64", page_data.get("content_length")),
        bigquery.ScalarQueryParameter("updated_fields", "STRING", page_data.get("updated_fields")),
    ]
    job_config = bigquery.QueryJobConfig(query_parameters=params)
    client.query(query, job_config=job_config).result()
    logger.info("Upserted page export metadata page_id=%s", page_data.get("page_id"))


def get_confluence_client():
    """Create and return Confluence client with credentials from Secret Manager."""
    logger.info("Initializing Confluence client")

    # Local/dev override (avoids Secret Manager dependencies when testing locally)
    env_url = os.environ.get("CONFLUENCE_URL")
    env_username = os.environ.get("CONFLUENCE_USERNAME")
    env_token = os.environ.get("CONFLUENCE_API_TOKEN")

    if env_url and env_username and env_token:
        logger.info("Using Confluence credentials from environment variables")
        url = sanitize_secret_text(env_url)
        username = sanitize_secret_text(env_username)
        api_token = sanitize_secret_text(env_token)
    else:
        logger.info("Using Confluence credentials from Secret Manager")
        url = sanitize_secret_text(retrieve_secret_manager_secret_value(PROJECT_ID, "confluence-url"))
        username = sanitize_secret_text(retrieve_secret_manager_secret_value(PROJECT_ID, "confluence-username"))
        api_token = sanitize_secret_text(retrieve_secret_manager_secret_value(PROJECT_ID, "confluence-api-token"))

    if not username or not api_token:
        raise ValueError("Confluence credentials missing (username/token empty after sanitization)")

    url = normalize_confluence_base_url(url)
    logger.info("Confluence base URL set to: %s", url)
    
    return Confluence(
        url=url,
        username=username,
        password=api_token,
        cloud=True
    )


def sanitize_filename(filename):
    """Make filename safe for storage."""
    invalid_chars = '<>:"/\\|?*'
    for char in invalid_chars:
        filename = filename.replace(char, '_')
    return filename


def upload_to_gcs(content: str, blob_name: str) -> str:
    """
    Upload content to Google Cloud Storage.
    
    Args:
        content: Text content to upload
        blob_name: Name/path of the blob in GCS
        
    Returns:
        GCS URI of uploaded file
    """
    try:
        storage_client = storage.Client(project=PROJECT_ID)
        bucket = storage_client.bucket(BUCKET_NAME)
        blob = bucket.blob(blob_name)
        
        blob.upload_from_string(content, content_type='text/markdown')
        
        gcs_uri = f"gs://{BUCKET_NAME}/{blob_name}"
        logger.info(f"Uploaded to GCS: {gcs_uri}")
        return gcs_uri
        
    except Exception as e:
        logger.error(f"Error uploading to GCS: {str(e)}")
        raise


def save_to_bigquery(page_data: dict):
    """
    Save page metadata to BigQuery.
    
    Args:
        page_data: Dictionary with page metadata
    """
    # Backwards-compatible shim: keep old name but do an upsert.
    upsert_page_export_to_bigquery(page_data)


def export_page_to_storage(confluence, page_id: str, space_key: str):
    """
    Export a single Confluence page to GCS and save metadata to BigQuery.
    
    Args:
        confluence: Confluence client
        page_id: Page ID to export
        space_key: Space key
        
    Returns:
        Dictionary with export results
    """
    try:
        logger.info("Exporting page_id=%s space=%s", page_id, space_key)

        # Get page content
        page = confluence.get_page_by_id(page_id, expand='body.storage,version')
        
        title = page['title']
        html_content = page['body']['storage']['value']
        version = page['version']['number']
        last_modified = _parse_timestamp(page.get("version", {}).get("when"))
        page_url = _build_page_url(confluence, page)
        
        # Convert to Markdown
        markdown_content = md(html_content, heading_style="ATX")

        # Plain text for embedding
        body_text = _html_to_text(html_content)
        content_hash = _compute_sha256(body_text)

        # Check what changed to avoid re-exporting unchanged pages
        ensure_bigquery_resources()
        bq_client = get_bq_client()
        existing = _fetch_existing_export_row(bq_client, page_id)
        changed_fields: list[str] = []
        if existing:
            if existing.get("title") != title:
                changed_fields.append("title")
            if existing.get("version") != version:
                changed_fields.append("version")
            if existing.get("content_hash") != content_hash:
                changed_fields.append("body_text")
            if existing.get("page_url") != page_url:
                changed_fields.append("page_url")

            # If nothing meaningful changed, skip uploading + updating.
            if not changed_fields:
                logger.info(
                    "No changes detected for page_id=%s (version=%s); skipping export",
                    page_id,
                    version,
                )
                return {
                    'status': 'skipped',
                    'page_id': page_id,
                    'title': title,
                    'reason': 'no_changes',
                }
        
        exported_at_dt = utc_now()
        exported_at = exported_at_dt.isoformat().replace("+00:00", "Z")

        # Add metadata header
        full_content = f"""# {title}

**Space:** {space_key}
**Page ID:** {page_id}
**Version:** {version}
**URL:** {page_url or ''}
**Exported:** {exported_at}

{markdown_content}"""
        
        # Upload to GCS
        blob_name = f"{space_key}/{sanitize_filename(title)}_{page_id}.md"
        gcs_uri = upload_to_gcs(full_content, blob_name)
        
        # Save metadata to BigQuery
        page_data = {
            'page_id': page_id,
            'space_key': space_key,
            'title': title,
            'version': version,
            'page_url': page_url,
            'body_markdown': markdown_content,
            'body_text': body_text,
            'content_hash': content_hash,
            'last_modified': last_modified,
            'gcs_uri': gcs_uri,
            'export_timestamp': exported_at_dt,
            'content_length': len(body_text) if body_text is not None else None,
            'updated_fields': ",".join(changed_fields) if changed_fields else None,
        }
        save_to_bigquery(page_data)
        
        logger.info("Successfully exported page space=%s title=%s", space_key, title)
        return {
            'status': 'success',
            'page_id': page_id,
            'title': title,
            'gcs_uri': gcs_uri
        }
        
    except Exception as e:
        logger.error(f"Error exporting page {page_id}: {str(e)}")
        return {
            'status': 'error',
            'page_id': page_id,
            'error': str(e)
        }


def export_space(confluence, space_key: str):
    """
    Export all pages from a Confluence space.
    
    Args:
        confluence: Confluence client
        space_key: Space key to export
        
    Returns:
        Dictionary with export results
    """
    logger.info(
        "Starting export for space=%s (project=%s bucket=%s bq=%s.%s)",
        space_key,
        PROJECT_ID,
        BUCKET_NAME,
        DATASET_ID,
        TABLE_ID,
    )
    
    results = {
        'space_key': space_key,
        'total_pages': 0,
        'successful': 0,
        'failed': 0,
        'pages': []
    }
    
    # Get all pages in the space
    start = 0
    limit = 50

    # Quick sanity check: can we see the space metadata?
    try:
        space_info = confluence.get_space(space_key)
        if isinstance(space_info, dict):
            logger.info(
                "Confluence space access ok space=%s name=%s type=%s",
                space_key,
                space_info.get("name"),
                space_info.get("type"),
            )
        else:
            logger.info("Confluence space access ok space=%s", space_key)
    except Exception as e:
        logger.error("Failed to fetch Confluence space metadata space=%s: %s", space_key, str(e), exc_info=True)
    
    while True:
        try:
            response = confluence.get_all_pages_from_space(
                space_key,
                start=start,
                limit=limit,
                expand='version'
            )

            # atlassian-python-api returns a list; older patterns may return {"results": [...]}
            if isinstance(response, list):
                pages = response
            elif isinstance(response, dict):
                pages = response.get('results', [])
            else:
                pages = []

            logger.info("Fetched %d pages from space=%s (start=%d limit=%d)", len(pages), space_key, start, limit)
            if not pages:
                break
            
            results['total_pages'] += len(pages)
            
            # Export each page
            for idx, page in enumerate(pages, start=1):
                page_id = page['id']
                if idx == 1 or idx % 10 == 0:
                    logger.info(
                        "Progress space=%s batch_start=%d exported_so_far=%d/%d",
                        space_key,
                        start,
                        results['successful'] + results['failed'],
                        results['total_pages'],
                    )
                page_result = export_page_to_storage(confluence, page_id, space_key)
                results['pages'].append(page_result)
                
                if page_result['status'] in ('success', 'skipped'):
                    results['successful'] += 1
                else:
                    results['failed'] += 1
            
            # Check if there are more pages
            if len(pages) < limit:
                break
                
            start += limit
            
        except Exception as e:
            logger.error(f"Error fetching pages from space {space_key}: {str(e)}", exc_info=True)
            break
    
    if results['total_pages'] == 0:
        logger.warning(
            "No pages found for space=%s. This can mean: wrong space key, Confluence permissions, or Confluence base URL not pointing to /wiki.",
            space_key,
        )

    logger.info(f"Completed export for space {space_key}: {results['successful']}/{results['total_pages']} pages")
    return results


def export_all_spaces(confluence):
    """
    Export all Confluence spaces.
    
    Args:
        confluence: Confluence client
        
    Returns:
        Dictionary with export results for all spaces
    """
    logger.info("Starting export of all Confluence spaces")
    
    try:
        spaces_response: Any = confluence.get_all_spaces(start=0, limit=500)
        if isinstance(spaces_response, dict):
            spaces = spaces_response.get('results', [])
        elif isinstance(spaces_response, list):
            spaces = spaces_response
        else:
            spaces = []
        logger.info("Found %d spaces", len(spaces))
        
        results = {
            'total_spaces': len(spaces),
            'spaces': []
        }
        
        for space in spaces:
            space_key = space['key']
            space_name = space['name']
            
            logger.info(f"Exporting space: {space_name} ({space_key})")
            space_result = export_space(confluence, space_key)
            space_result['space_name'] = space_name
            results['spaces'].append(space_result)
        
        logger.info("Completed export of all spaces")
        return results
        
    except Exception as e:
        logger.error(f"Error exporting all spaces: {str(e)}")
        raise


@functions_framework.http
def main(request):
    """
    Cloud Functions entry point for Confluence export.
    Triggered by Cloud Scheduler or manual HTTP request.
    
    Args:
        request: Flask request object
        
    Returns:
        Tuple of (response_dict, status_code)
    """
    try:
        trace = request.headers.get("X-Cloud-Trace-Context") or request.headers.get("x-cloud-trace-context")
        logger.info(
            "Received export request method=%s content_type=%s trace=%s",
            request.method,
            request.content_type,
            trace,
        )
        logger.info(
            "Config service_version=%s project=%s bucket=%s bq_table=%s.%s.%s",
            SERVICE_VERSION,
            PROJECT_ID,
            BUCKET_NAME,
            PROJECT_ID,
            DATASET_ID,
            TABLE_ID,
        )
        
        # Get Confluence client
        confluence = get_confluence_client()
        
        # Check if specific space is requested
        space_key = None
        if request.method == 'POST':
            try:
                request_json = request.get_json(silent=True)
                if request_json:
                    space_key = request_json.get('space_key')
            except:
                pass

        logger.info("Request parsed space_key=%s", space_key)
        
        # Perform export
        if space_key:
            logger.info(f"Exporting specific space: {space_key}")
            results = export_space(confluence, space_key)
        else:
            logger.info("Exporting all spaces")
            results = export_all_spaces(confluence)
        
        return {
            'status': 'success',
            'timestamp': utc_now_rfc3339(),
            'results': results
        }, 200
        
    except Exception as e:
        logger.error(f"Error in export handler: {str(e)}", exc_info=True)
        return {
            'status': 'error',
            'error': str(e),
            'timestamp': utc_now_rfc3339()
        }, 500
