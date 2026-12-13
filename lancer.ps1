# Lance Neo4j (dans une nouvelle fenêtre) puis l'application Streamlit.
# Utilisation : clic droit > Exécuter avec PowerShell, ou dans le terminal VS Code :  .\lancer.ps1
$neo = "$env:USERPROFILE\neo4j-local"
$env:JAVA_HOME = "$neo\jdk\jdk-21.0.13.1+2"
$env:Path = "$env:JAVA_HOME\bin;$env:Path"

$up = Test-NetConnection localhost -Port 7687 -InformationLevel Quiet -WarningAction SilentlyContinue
if (-not $up) {
    Write-Host "Démarrage de Neo4j..."
    Start-Process cmd -ArgumentList "/k", "set JAVA_HOME=$env:JAVA_HOME && `"$neo\neo4j-community-5.26.0\bin\neo4j.bat`" console"
    while (-not (Test-NetConnection localhost -Port 7687 -InformationLevel Quiet -WarningAction SilentlyContinue)) { Start-Sleep 2 }
}
Write-Host "Neo4j prêt (http://localhost:7474, neo4j / motdepasse123)"

Set-Location "$PSScriptRoot\code"
$env:PYTHONIOENCODING = "utf-8"
& .\.venv\Scripts\python.exe -m streamlit run app.py
