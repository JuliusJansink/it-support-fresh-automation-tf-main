#!/usr/bin/env python3
"""
Deployment script for the Embeddings Generation Cloud Run Job
"""

import subprocess
import sys
from pathlib import Path


def deploy_embeddings_job(
    project_id: str = "kg-it-support-fresh-auto-stg",
    image_name: str = "fresh-service-embeddings",
    tag: str = "latest"
) -> None:
    """
    Build and deploy the Embeddings Generation Cloud Run Job.
    
    Args:
        project_id: GCP project ID
        image_name: Name of the Docker image
        tag: Docker image tag
    """
    print("\033[92mBuilding and deploying Embeddings Generation Job...\033[0m")
    
    script_dir = Path(__file__).parent
    work_dir = script_dir / "service_embeddings"
    
    if not work_dir.exists():
        print(f"\033[91mError: Directory {work_dir} does not exist\033[0m")
        sys.exit(1)
    
    print("\n\033[96mBuilding Docker image...\033[0m")
    image_uri = f"gcr.io/{project_id}/{image_name}:{tag}"
    
    try:
        subprocess.run(
            [
                "gcloud", "builds", "submit",
                "--tag", image_uri,
                "--project", project_id
            ],
            cwd=work_dir,
            check=True
        )
    except subprocess.CalledProcessError as e:
        print(f"\033[91mError building Docker image: {e}\033[0m")
        sys.exit(1)
    
    print("\n\033[92mDocker image built and pushed successfully!\033[0m")
    print(f"\033[93mImage: {image_uri}\033[0m")
    print("\n\033[96mNext steps:\033[0m")
    print("1. Apply Terraform: cd kg-it-support-fresh-auto-stg && terraform apply")
    print("2. Trigger the job manually to generate embeddings:")
    print(f"   gcloud run jobs execute fresh-service-embeddings-job --region europe-west1 --project {project_id}")


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Deploy Embeddings Generation Cloud Run Job"
    )
    parser.add_argument(
        "--project-id",
        default="kg-it-support-fresh-auto-stg",
        help="GCP project ID"
    )
    parser.add_argument(
        "--image-name",
        default="fresh-service-embeddings",
        help="Docker image name"
    )
    parser.add_argument(
        "--tag",
        default="latest",
        help="Docker image tag"
    )
    
    args = parser.parse_args()
    
    deploy_embeddings_job(
        project_id=args.project_id,
        image_name=args.image_name,
        tag=args.tag
    )
