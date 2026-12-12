# Brings up stack 2 (EKS) and deploys AERA. Costs roughly $0.37 an hour while up.
# Run:  powershell -ExecutionPolicy Bypass -File .\scripts\up.ps1
# UNTESTED on real AWS: the first run is the test.

. "$PSScriptRoot\common.ps1"

Write-Step "Checking AWS account"
Assert-AwsAccount

Write-Step "Terraform apply, stack 2 (type yes when asked)"
Invoke-Native terraform @("-chdir=infra/stack2", "init", "-input=false")
Invoke-Native terraform @("-chdir=infra/stack2", "apply", "-var=kubernetes_version=$KubernetesVersion")

Write-Step "Reading Terraform outputs"
$vpcId    = Get-NativeOutput terraform @("-chdir=infra/stack2", "output", "-raw", "vpc_id")
$rolesRaw = Get-NativeOutput terraform @("-chdir=infra/stack2", "output", "-json", "irsa_role_arns")
$roles    = $rolesRaw | ConvertFrom-Json
$lbcRole  = $roles.'lb-controller'
$esoRole  = $roles.'external-secrets'
if (-not $vpcId -or -not $lbcRole -or -not $esoRole) { throw "Missing a Terraform output (vpc_id or IRSA role ARNs)." }
Write-Host "VPC: $vpcId"
Write-Host "LB controller role: $lbcRole"
Write-Host "External Secrets role: $esoRole"

Write-Step "Updating kubeconfig"
Invoke-Native aws @("eks", "update-kubeconfig", "--region", $Region, "--name", $ClusterName)
Invoke-Native kubectl @("get", "nodes")

Write-Step "Updating Helm repos"
Invoke-Native helm @("repo", "add", "eks", "https://aws.github.io/eks-charts", "--force-update")
Invoke-Native helm @("repo", "add", "external-secrets", "https://charts.external-secrets.io", "--force-update")
Invoke-Native helm @("repo", "update")

Write-Step "Installing AWS Load Balancer Controller $LbcChartVersion"
Invoke-Native helm @(
    "upgrade", "--install", "aws-load-balancer-controller", "eks/aws-load-balancer-controller",
    "--version", $LbcChartVersion,
    "--namespace", "kube-system",
    "--set", "clusterName=$ClusterName",
    "--set", "region=$Region",
    "--set", "vpcId=$vpcId",
    "--set", "serviceAccount.create=true",
    "--set", "serviceAccount.name=aws-load-balancer-controller",
    "--set", "serviceAccount.annotations.eks\.amazonaws\.com/role-arn=$lbcRole",
    "--wait", "--timeout", "5m"
)

Write-Step "Installing External Secrets $EsoChartVersion"
Invoke-Native helm @(
    "upgrade", "--install", "external-secrets", "external-secrets/external-secrets",
    "--version", $EsoChartVersion,
    "--namespace", "external-secrets", "--create-namespace",
    "--set", "installCRDs=true",
    "--set", "serviceAccount.create=true",
    "--set", "serviceAccount.name=external-secrets",
    "--set", "serviceAccount.annotations.eks\.amazonaws\.com/role-arn=$esoRole",
    "--wait", "--timeout", "5m"
)
Invoke-Native kubectl @("wait", "--for=condition=Established", "crd/clustersecretstores.external-secrets.io", "crd/externalsecrets.external-secrets.io", "--timeout=120s")

Write-Step "Creating namespace and applying External Secrets resources"
Invoke-Native kubectl @("apply", "-f", "k8s/namespace.yaml")
Invoke-WithRetry { Invoke-Native kubectl @("apply", "-f", "k8s-eso") }

Write-Step "Waiting for the aera-secrets Kubernetes Secret to be built"
if (-not (Test-Native kubectl @("wait", "--for=condition=Ready", "externalsecret/aera-secrets", "-n", $Namespace, "--timeout=180s"))) {
    Write-Host "ExternalSecret did not become Ready. Details:" -ForegroundColor Red
    & kubectl describe externalsecret aera-secrets -n $Namespace
    throw "aera-secrets was not created. Fix this, then re-run up.ps1 or run down.ps1. The cluster is still billing."
}

Write-Step "Applying the application manifests"
Invoke-Native kubectl @("delete", "job", "aera-migrate", "-n", $Namespace, "--ignore-not-found")
Invoke-Native kubectl @("apply", "-k", "k8s")

Write-Step "Waiting for the migration job (up to 10 minutes; the first image pull is slow)"
if (-not (Test-Native kubectl @("wait", "--for=condition=complete", "job/aera-migrate", "-n", $Namespace, "--timeout=600s"))) {
    Write-Host "Migration job did not complete. Logs:" -ForegroundColor Red
    & kubectl logs job/aera-migrate -n $Namespace --tail=60
    & kubectl get pods -n $Namespace
    throw "Migration failed. The cluster is still billing; fix it or run down.ps1."
}
Write-Host "Migrations completed."

Write-Step "Waiting for the load balancer address (up to 5 minutes)"
$albHost = ""
for ($i = 1; $i -le 20; $i++) {
    $albHost = Get-NativeOutput kubectl @("get", "ingress", "aera", "-n", $Namespace, "-o", "jsonpath={.status.loadBalancer.ingress[0].hostname}")
    if ($albHost) { break }
    Start-Sleep -Seconds 15
}
if (-not $albHost) {
    Write-Host "No ALB address appeared. Ingress details:" -ForegroundColor Red
    & kubectl describe ingress aera -n $Namespace
    & kubectl logs -n kube-system deployment/aws-load-balancer-controller --tail=40
    throw "ALB was not created. The cluster is still billing; paste the output above or run down.ps1."
}
Write-Host "ALB: $albHost"

Write-Step "Creating Route 53 alias records"
$albZone = Get-NativeOutput aws @("elbv2", "describe-load-balancers", "--region", $Region,
    "--query", "LoadBalancers[?DNSName=='$albHost'].CanonicalHostedZoneId | [0]", "--output", "text")
if (-not $albZone -or $albZone -eq "None") { throw "Could not find the ALB's hosted zone id for $albHost." }
$zoneId = Get-ZoneId

$changes = @()
foreach ($h in $AppHosts) {
    $changes += @{
        Action            = "UPSERT"
        ResourceRecordSet = @{
            Name        = $h
            Type        = "A"
            AliasTarget = @{ HostedZoneId = $albZone; DNSName = $albHost; EvaluateTargetHealth = $false }
        }
    }
}
Submit-Route53Change -ZoneId $zoneId -Changes $changes -Comment "AERA up.ps1"

Write-Step "Current pods"
Invoke-Native kubectl @("get", "pods", "-n", $Namespace)

Write-Host ""
Write-Host "Up. App: https://aera.prabhavak.in   API: https://api.aera.prabhavak.in" -ForegroundColor Green
Write-Host "Targets can take a few minutes to turn healthy; DNS can take a few minutes too."
Write-Host "The cluster is billing (about 0.37 USD an hour). Run scripts\down.ps1 when finished." -ForegroundColor Yellow