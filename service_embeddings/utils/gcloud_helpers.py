"""Google Cloud helper utilities."""

from google.cloud import secretmanager


def retrieve_secret_manager_secret_value(project_id: str, secret_id: str, version_id: str = "latest") -> str:
    """
    Retrieve a secret value from Google Secret Manager.
    
    Args:
        project_id: GCP project ID
        secret_id: Secret ID
        version_id: Secret version (default: "latest")
    
    Returns:
        Secret value as string
    """
    client = secretmanager.SecretManagerServiceClient()
    name = f"projects/{project_id}/secrets/{secret_id}/versions/{version_id}"
    response = client.access_secret_version(request={"name": name})
    return response.payload.data.decode("UTF-8")
