# Tears down stack 2. Order matters: Ingress first (so the controller removes the ALB),
# then DNS records, then Terraform destroy.
# Run:  powershell -ExecutionPolicy Bypass -File .\scripts\down.ps1
# UNTESTED on real AWS.

. "$PSScriptRoot\common.ps1"

function Get-AeraAlbArns {
    Get-NativeOutput aws @("resourcegroupstaggingapi", "get-resources", "--region", $Region,
        "--resource-type-filters", "elasticloadbalancing:loadbalancer",
        "--tag-filters", "Key=elbv2.k8s.aws/cluster,Values=$ClusterName",
        "--query", "ResourceTagMappingList[].ResourceARN", "--output", "text")
}

function Get-AeraSecurityGroups {
    Get-NativeOutput aws @("ec2", "describe-security-groups", "--region", $Region,
        "--filters", "Name=tag:elbv2.k8s.aws/cluster,Values=$ClusterName",
        "--query", "SecurityGroups[].GroupId", "--output", "text")
}

function Test-Empty { param([string]$Text) return (-not $Text) -or ($Text -eq "None") }

Write-Step "Checking AWS account"
Assert-AwsAccount

$clusterExists = Test-Native aws @("eks", "describe-cluster", "--name", $ClusterName, "--region", $Region)

if ($clusterExists) {
    Write-Step "Updating kubeconfig and deleting the Ingress (the controller removes the ALB)"
    Invoke-Native aws @("eks", "update-kubeconfig", "--region", $Region, "--name", $ClusterName)
    Invoke-Native kubectl @("delete", "ingress", "aera", "-n", $Namespace, "--ignore-not-found", "--timeout=300s")
} else {
    Write-Host "No EKS cluster found; skipping the Ingress step."
}

Write-Step "Waiting until the ALB is gone"
$attempts = 1
if ($clusterExists) { $attempts = 40 }   # 40 x 15 s = 10 minutes
for ($i = 1; $i -le $attempts; $i++) {
    $albs = Get-AeraAlbArns
    if (Test-Empty $albs) { break }
    if ($i -lt $attempts) { Start-Sleep -Seconds 15 }
}
if (-not (Test-Empty $albs)) {
    throw "An ALB tagged for this cluster still exists: $albs . NOT destroying stack 2. Check the EC2 console (Load Balancers) and delete it, or re-run."
}
Write-Host "ALB gone."

Write-Step "Checking for leftover load balancer security groups (free, but they block a later stack 1 destroy)"
for ($i = 1; $i -le 20; $i++) {
    $sgs = Get-AeraSecurityGroups
    if (Test-Empty $sgs) { break }
    Start-Sleep -Seconds 15
}
if (-not (Test-Empty $sgs)) {
    Write-Host "WARNING: security groups still present: $sgs . They cost nothing but delete them before destroying stack 1." -ForegroundColor Yellow
} else {
    Write-Host "No leftover security groups."
}

Write-Step "Removing Route 53 alias records"
$zoneId = Get-ZoneId
$recordsJson = Get-NativeOutput aws @("route53", "list-resource-record-sets", "--hosted-zone-id", $zoneId,
    "--query", "ResourceRecordSets[?Type=='A']", "--output", "json")
$records = @()
if ($recordsJson) { $records = @($recordsJson | ConvertFrom-Json) }
$wanted = $AppHosts | ForEach-Object { "$_." }
$changes = @()
foreach ($r in $records) {
    if ($wanted -contains $r.Name) {
        $changes += @{ Action = "DELETE"; ResourceRecordSet = $r }
    }
}
if ($changes.Count -gt 0) {
    Submit-Route53Change -ZoneId $zoneId -Changes $changes -Comment "AERA down.ps1"
    Write-Host "Deleted $($changes.Count) record(s)."
} else {
    Write-Host "No alias records to delete."
}

Write-Step "Terraform destroy, stack 2 (type yes when asked)"
Invoke-Native terraform @("-chdir=infra/stack2", "destroy", "-var=kubernetes_version=$KubernetesVersion")

Write-Step "Verifying nothing billable is left"
Write-Host "EKS clusters:"
Invoke-Native aws @("eks", "list-clusters", "--region", $Region, "--output", "text")
Write-Host "NAT gateways not deleted:"
Invoke-Native aws @("ec2", "describe-nat-gateways", "--region", $Region,
    "--filter", "Name=state,Values=pending,available",
    "--query", "NatGateways[].NatGatewayId", "--output", "text")
Write-Host "Elastic IPs:"
Invoke-Native aws @("ec2", "describe-addresses", "--region", $Region, "--query", "Addresses[].PublicIp", "--output", "text")
Write-Host "Load balancers:"
Invoke-Native aws @("elbv2", "describe-load-balancers", "--region", $Region, "--query", "LoadBalancers[].DNSName", "--output", "text")

Write-Host ""
Write-Host "Down. Empty lines above mean nothing is left. Stack 1 (RDS and the free pieces) is still running." -ForegroundColor Green