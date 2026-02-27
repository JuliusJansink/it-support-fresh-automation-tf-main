# Build Docker images for production scheduled jobs
# Run this in Cloud Shell before running terraform apply

$PROJECT_ID = "kg-it-support-fresh-auto-prd"

Write-Host "Building Docker images for $PROJECT_ID..." -ForegroundColor Green

# Build fresh-service-export image
Write-Host "Building fresh-service-export..." -ForegroundColor Yellow
Set-Location freshservice_export
gcloud builds submit --tag gcr.io/$PROJECT_ID/fresh-service-export:latest --project=$PROJECT_ID
Set-Location ..

# Build fresh-service-tickets image (for notes script)
Write-Host "Building fresh-service-tickets..." -ForegroundColor Yellow
Set-Location freshservice_notes_script
gcloud builds submit --tag gcr.io/$PROJECT_ID/fresh-service-tickets:latest --project=$PROJECT_ID
Set-Location ..

Write-Host ""
Write-Host "✅ All Docker images built successfully!" -ForegroundColor Green
Write-Host ""
Write-Host "Next steps:" -ForegroundColor Cyan
Write-Host "1. cd kg-it-support-fresh-auto-prd"
Write-Host "2. terraform init"
Write-Host "3. terraform apply"
