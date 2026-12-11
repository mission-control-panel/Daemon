# build.ps1 — delegates to daemon.spec (canonical PyInstaller spec).
# Spec bundles datas: assets/ (incl. daemon_config_template.json, required at
# runtime by src/config.py) and src/.
Write-Host "Building Daemon executable..."
py -m PyInstaller --noconfirm daemon.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
Write-Host "Build complete! Executable is in dist/Daemon/."
