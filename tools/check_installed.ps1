# Installs the built installer for this user, starts ANVAYA as a person would, photographs it and closes it.
$ErrorActionPreference = 'Stop'
$setup = Get-ChildItem desktop/src-tauri/target/release/bundle/nsis/*-setup.exe | Select-Object -First 1
"{0}: {1:n0} MB" -f $setup.Name, ($setup.Length / 1MB)
New-Item -ItemType Directory -Force check | Out-Null
$began = Get-Date
Start-Process $setup.FullName -ArgumentList '/S' -Wait
$dir = Join-Path $env:LOCALAPPDATA 'ANVAYA'
"installed in {0:n0} s" -f ((Get-Date) - $began).TotalSeconds
Get-ChildItem $dir | Select-Object Name | Out-String

function Photo($name) {
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $p = New-Object System.Drawing.Bitmap $b.Width, $b.Height
  [System.Drawing.Graphics]::FromImage($p).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
  $p.Save("$PWD\check\$name.png")
}
function Ours { Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.ExecutablePath -like "$dir*" } }

# Lets check_window.py drive the window. Windows ignores the environment variable for administrators, so use the policy (this machine is thrown away).
$key = 'HKLM:\Software\Policies\Microsoft\Edge\WebView2\AdditionalBrowserArguments'
New-Item -Path $key -Force | Out-Null
New-ItemProperty -Path $key -Name 'anvaya.exe' -Value '--remote-debugging-port=9222' -Force | Out-Null
$app = Start-Process (Join-Path $dir 'anvaya.exe') -PassThru
$data = Join-Path $env:LOCALAPPDATA 'io.github.masudranamondal1-lgtm.anvaya\data'
foreach ($i in 1..60) { Start-Sleep 1; if (Test-Path "$data\textencode.db") { break } }
if (-not (Test-Path "$data\textencode.db")) { Photo 'failed'; Get-Content "$data\*.log" -ErrorAction SilentlyContinue; throw 'ANVAYA did not start.' }
"database made after $i s"
Start-Sleep 12
Photo 'open'
Get-Content "$data\*.log"
if ($app.HasExited) { throw 'The window closed by itself.' }
if (-not (Ours)) { throw 'The service is not running.' }
python tools/check_window.py
if ($LASTEXITCODE) {
  Photo 'failed'
  Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'" | Select-Object -First 1 -ExpandProperty CommandLine
  throw 'Using the window failed.' }
Photo 'after'
[void]$app.CloseMainWindow()
if (-not $app.WaitForExit(15000)) { throw 'The window did not close.' }
Start-Sleep 2
if (Ours) { throw 'The service still runs after the window was closed.' }
'closed, and nothing is left running'

Start-Process (Join-Path $dir 'uninstall.exe') -ArgumentList '/S' -Wait
Start-Sleep 5
if (-not (Test-Path "$data\textencode.db")) { throw 'Uninstalling removed the data.' }
"uninstalled; the data is still there; program folder left behind: $(Test-Path $dir)"
