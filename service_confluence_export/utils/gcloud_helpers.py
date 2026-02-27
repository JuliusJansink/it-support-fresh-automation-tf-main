"""Helper functions for Google Cloud services."""

from google.cloud import secretmanager
import logging

logger = logging.getLogger(__name__)


def retrieve_secret_manager_secret_value(project_id: str, secret_id: str) -> str:
    """
    Retrieve a secret value from Google Secret Manager.
    
    Args:
        project_id: GCP project ID
        secret_id: Secret ID to retrieve
        
    Returns:
        Secret value as string
    """
    client = secretmanager.SecretManagerServiceClient()
    name = f"projects/{project_id}/secrets/{secret_id}/versions/latest"
    
    try:
        response = client.access_secret_version(request={"name": name})
        secret_value = response.payload.data.decode('UTF-8')
        logger.info(f"Successfully retrieved secret: {secret_id}")
        return secret_value
    except Exception as e:
        logger.error(f"Error retrieving secret {secret_id}: {str(e)}")
        raise
