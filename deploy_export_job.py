#!/usr/bin/env python3
"""
Deployment script for FreshService Export Cloud Run Job
This script builds and pushes the Docker image to Google Container Registry
"""

import subprocess
import sys
import os
from pathlib import Path


def deploy_export_job(
    project_id: str = "kg-it-support-fresh-auto-stg",
    image_name: str = "fresh-service-export",
    tag: str = "latest"
) -> None:
    """
    Build and deploy the FreshService Export Cloud Run Job.
    
    Args:
        project_id: GCP project ID
        image_name: Name of the Docker image
        tag: Docker image tag
    
    Raises:
        subprocess.CalledProcessError: If any gcloud command fails
    """
    print("\033[92mBuilding and deploying FreshService Export Job...\033[0m")
    
    # Get the script directory and navigate to freshservice_export
    script_dir = Path(__file__).parent
    work_dir = script_dir / "freshservice_export"
    
    if not work_dir.exists():
        print(f"\033[91mError: Directory {work_dir} does not exist\033[0m")
        sys.exit(1)
    
    # Build the Docker image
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


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Deploy FreshService Export Cloud Run Job"
    )
    parser.add_argument(
        "--project-id",
        default="kg-it-support-fresh-auto-stg",
        help="GCP project ID (default: kg-it-support-fresh-auto-stg)"
    )
    parser.add_argument(
        "--image-name",
        default="fresh-service-export",
        help="Docker image name (default: fresh-service-export)"
    )
    parser.add_argument(
        "--tag",
        default="latest",
        help="Docker image tag (default: latest)"
    )
    
    args = parser.parse_args()
    
    deploy_export_job(
        project_id=args.project_id,
        image_name=args.image_name,
        tag=args.tag
    )
