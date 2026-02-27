#!/usr/bin/env pwsh
<#
.SYNOPSIS
    Deploy Confluence Export Service to GCP

.DESCRIPTION
    This script helps deploy the Confluence Export Service by:
    1. Configuring GCP project
    2. Setting up Secret Manager secrets
    3. Deploying infrastructure with Terraform

.PARAMETER Project
    GCP Project ID (default: kg-it-support-fresh-auto-stg)

.PARAMETER ConfluenceUrl
    Confluence URL (default: https://kramphub.atlassian.net/)

.EXAMPLE
    .\deploy.ps1
    Prompts for all required information and deploys

.EXAMPLE
    .\deploy.ps1 -Project kg-it-support-fresh-auto-prd
    Deploy to production project
#>

param(
    [Parameter()]
    [string]$Project = "kg-it-support-fresh-auto-stg",
    
    [Parameter()]
    [string]$ConfluenceUrl = "https://kramphub.atlassian.net/"
)

# Color output functions
function Write-Success {
    param([string]$Message)
    Write-Host "✓ $Message" -ForegroundColor Green
}

function Write-Info {
    param([string]$Message)
    Write-Host "ℹ $Message" -ForegroundColor Cyan
}

function Write-Warning {
    param([string]$Message)
    Write-Host "⚠ $Message" -ForegroundColor Yellow
}

function Write-Error {
    param([string]$Message)
    Write-Host "✗ $Message" -ForegroundColor Red
}

function Write-Step {
    param([string]$Message)
    Write-Host "`n═══════════════════════════════════════════════════" -ForegroundColor Magenta
    Write-Host " $Message" -ForegroundColor Magenta
    Write-Host "═══════════════════════════════════════════════════" -ForegroundColor Magenta
}

# Banner
Write-Host @"
╔═══════════════════════════════════════════════════╗
║   Confluence Export Service Deployment Script    ║
║                                                   ║
║   Project: $Project
║                                                   ║
╚═══════════════════════════════════════════════════╝
"@ -ForegroundColor Cyan

# Check prerequisites
Write-Step "Step 1: Checking Prerequisites"

Write-Info "Checking gcloud..."
try {
    $gcloudVersion = gcloud version --format="value(version)" 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Success "gcloud CLI installed"
    } else {
        throw "gcloud not found"
    }
} catch {
    Write-Error "gcloud CLI not found. Please install it from: https://cloud.google.com/sdk/install"
    exit 1
}

Write-Info "Checking Terraform..."
try {
    $terraformVersion = terraform version -json 2>$null | ConvertFrom-Json
    if ($LASTEXITCODE -eq 0) {
        Write-Success "Terraform installed (version $($terraformVersion.terraform_version))"
    } else {
        throw "terraform not found"
    }
} catch {
    Write-Error "Terraform not found. Please install it from: https://www.terraform.io/downloads"
    exit 1
}

# Set GCP project
Write-Step "Step 2: Configuring GCP Project"
Write-Info "Setting project to: $Project"
gcloud config set project $Project
if ($LASTEXITCODE -ne 0) {
    Write-Error "Failed to set GCP project. Please check your permissions."
    exit 1
}
Write-Success "Project configured"

# Get current user
$currentUser = gcloud config get-value account
Write-Success "Logged in as: $currentUser"

# Configure secrets
Write-Step "Step 3: Configuring Secret Manager"

Write-Info "Confluence URL: $ConfluenceUrl"
$storeUrl = Read-Host "Store this URL in Secret Manager? (Y/n)"
if ($storeUrl -ne "n") {
    $ConfluenceUrl | gcloud secrets versions add confluence-url --data-file=- 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Success "Confluence URL stored"
    } else {
        Write-Warning "Failed to store URL (secret may not exist yet - Terraform will create it)"
    }
}

Write-Info "Please enter your Confluence username (email):"
$username = Read-Host "Username"
if ($username) {
    $username | gcloud secrets versions add confluence-username --data-file=- 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Success "Username stored"
    } else {
        Write-Warning "Failed to store username (secret may not exist yet)"
    }
}

Write-Info @"
Please enter your Confluence API Token.
Get one from: https://id.atlassian.com/manage-profile/security/api-tokens
"@
$apiToken = Read-Host "API Token" -AsSecureString
$apiTokenPlain = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto(
    [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($apiToken))

if ($apiTokenPlain) {
    $apiTokenPlain | gcloud secrets versions add confluence-api-token --data-file=- 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Success "API Token stored"
    } else {
        Write-Warning "Failed to store API token (secret may not exist yet)"
    }
}

# Deploy with Terraform
Write-Step "Step 4: Deploying Infrastructure with Terraform"

$terraformDir = Join-Path $PSScriptRoot ".." "kg-it-support-fresh-auto-stg"
if (-not (Test-Path $terraformDir)) {
    Write-Error "Terraform directory not found: $terraformDir"
    exit 1
}

Write-Info "Navigating to: $terraformDir"
Push-Location $terraformDir

try {
    Write-Info "Initializing Terraform..."
    terraform init
    if ($LASTEXITCODE -ne 0) {
        throw "Terraform init failed"
    }
    Write-Success "Terraform initialized"

    Write-Info "Planning deployment..."
    terraform plan -out=tfplan
    if ($LASTEXITCODE -ne 0) {
        throw "Terraform plan failed"
    }
    Write-Success "Plan created"

    Write-Warning "Review the plan above. Ready to apply?"
    $apply = Read-Host "Apply changes? (yes/no)"
    
    if ($apply -eq "yes") {
        Write-Info "Applying Terraform configuration..."
        terraform apply tfplan
        if ($LASTEXITCODE -ne 0) {
            throw "Terraform apply failed"
        }
        Write-Success "Infrastructure deployed!"
    } else {
        Write-Warning "Deployment cancelled"
    }
} catch {
    Write-Error "Deployment failed: $_"
    exit 1
} finally {
    Pop-Location
}

# Retry storing secrets after Terraform creates them
if ($username -or $apiTokenPlain) {
    Write-Step "Step 5: Updating Secrets"
    
    if ($username) {
        Write-Info "Storing username..."
        $username | gcloud secrets versions add confluence-username --data-file=- 2>$null
        if ($LASTEXITCODE -eq 0) {
            Write-Success "Username updated"
        }
    }
    
    if ($apiTokenPlain) {
        Write-Info "Storing API token..."
        $apiTokenPlain | gcloud secrets versions add confluence-api-token --data-file=- 2>$null
        if ($LASTEXITCODE -eq 0) {
            Write-Success "API token updated"
        }
    }
    
    $ConfluenceUrl | gcloud secrets versions add confluence-url --data-file=- 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Success "URL updated"
    }
}

# Final steps
Write-Step "✓ Deployment Complete!"

Write-Host @"

═══════════════════════════════════════════════════
 Next Steps
═══════════════════════════════════════════════════

1. View your Cloud Run service:
   gcloud run services list --region=europe-west1

2. Test the export manually:
   gcloud scheduler jobs run confluence-export-q1 --location=europe-west1

3. View logs:
   gcloud logging read "resource.type=cloud_run_revision" --limit=20

4. Query exported data:
   Open BigQuery: https://console.cloud.google.com/bigquery?project=$Project

═══════════════════════════════════════════════════
 Scheduled Exports
═══════════════════════════════════════════════════

The service will automatically export quarterly:
• Q1: January 1 at 02:00
• Q2: April 1 at 02:00
• Q3: July 1 at 02:00
• Q4: October 1 at 02:00

═══════════════════════════════════════════════════

"@ -ForegroundColor Green

Write-Info "For more information, see: service_confluence_export/DEPLOYMENT_GUIDE.md"
