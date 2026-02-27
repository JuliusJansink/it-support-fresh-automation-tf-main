from tenacity import retry, stop_after_delay, wait_fixed
from google.cloud import secretmanager_v1


@retry(stop=stop_after_delay(90), wait=wait_fixed(5))
def retrieve_secret_manager_secret_value(project_id: str, secret_id: str) -> str:
    """
    Return the value of a secret from Secret Manager.

    Args:
        project_id (str): The GCP project, e.g. dv-cm-shared
        secret_id (str): The name of the secret, e.g. super-secret-password

    Returns:
        str: The value of the secret.
    """
    client = secretmanager_v1.SecretManagerServiceClient()
    secret_id = f"projects/{project_id}/secrets/{secret_id}/versions/latest"
    request = secretmanager_v1.AccessSecretVersionRequest(name=secret_id)
    return client.access_secret_version(request=request).payload.data.decode()
