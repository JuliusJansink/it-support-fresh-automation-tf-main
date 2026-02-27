#!/bin/bash
# Build Docker images for production scheduled jobs
# Run this in Cloud Shell before running terraform apply

set -e

PROJECT_ID="kg-it-support-fresh-auto-prd"

echo "Building Docker images for $PROJECT_ID..."

# Build fresh-service-export image
echo "Building fresh-service-export..."
cd freshservice_export
gcloud builds submit --tag gcr.io/$PROJECT_ID/fresh-service-export:latest --project=$PROJECT_ID
cd ..

# Build fresh-service-tickets image (for notes script)
echo "Building fresh-service-tickets..."
cd freshservice_notes_script
gcloud builds submit --tag gcr.io/$PROJECT_ID/fresh-service-tickets:latest --project=$PROJECT_ID
cd ..

echo "✅ All Docker images built successfully!"
echo ""
echo "Next steps:"
echo "1. cd kg-it-support-fresh-auto-prd"
echo "2. terraform init"
echo "3. terraform apply"
