@echo off
setlocal
dotnet nuget add source https://api.nuget.org/v3/index.json -n nuget.org >nul 2>&1
echo Building Quran-Azan.exe (Self-Contained Single File)...
dotnet publish QuranAzan.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -o dist
if errorlevel 1 (
    echo [ERROR] Build failed. Ensure .NET 8 SDK is installed:
    echo         winget install --id Microsoft.DotNet.SDK.8 -e --source winget
    exit /b 1
)
echo [OK] Built: dist\Quran-Azan.exe
