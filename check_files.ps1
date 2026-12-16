# Check for items.json file
$repoPath = "E:\Новая папка (4)\SteamModTracker-github"

Write-Host "Checking for sources/items.json..." -ForegroundColor Green

try {
    # Try using git to check if files exist
    $gitOutput = Invoke-Expression ("cd `"$repoPath`"; git ls-files sources/")
    Write-Host "`nGit output:" -ForegroundColor Yellow
    Write-Host $gitOutput
    
    if ($gitOutput -match "items.json") {
        Write-Host "`n=== items.json EXISTS ===" -ForegroundColor Green
    } else {
        Write-Host "`n=== items.json does NOT exist ===" -ForegroundColor Red
        
        # Show what files do exist
        if ($gitOutput) {
            Write-Host "`nExisting source files:"
            $gitOutput | ForEach-Object { Write-Host $_ -ForegroundColor Cyan }
        }
    }
} catch {
    Write-Host "Error: $_" -ForegroundColor Red
}
