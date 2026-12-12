# Draws the plugin's PNG icons (run with "npm run icons"). The live button pictures are drawn by the plugin
# itself (src/images.ts); the key-*.png files are only what a button shows before the plugin draws it.
Add-Type -AssemblyName System.Drawing
$out = Join-Path $PSScriptRoot "..\com.antvenom.glorymouseunlock.sdPlugin\imgs"
New-Item -ItemType Directory -Force $out | Out-Null

function New-Canvas([int]$size) {
  $bmp = New-Object System.Drawing.Bitmap $size, $size
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.SmoothingMode = "AntiAlias"; $g.TextRenderingHint = "AntiAliasGridFit"
  return @($bmp, $g)
}
function Save([System.Drawing.Bitmap]$bmp, $g, [string]$name) {
  $bmp.Save((Join-Path $out $name), [System.Drawing.Imaging.ImageFormat]::Png); $g.Dispose(); $bmp.Dispose()
}

# Mouse outline on a 20-unit grid (body, wheel, button split).
function Draw-Mouse($g, [float]$s, [float]$ox, [float]$oy, $pen) {
  $p = New-Object System.Drawing.Drawing2D.GraphicsPath
  $p.AddArc($ox + 0*$s, $oy + 0*$s, 10*$s, 10*$s, 180, 180)
  $p.AddLine($ox + 10*$s, $oy + 5*$s, $ox + 10*$s, $oy + 11*$s)
  $p.AddArc($ox + 0*$s, $oy + 6*$s, 10*$s, 10*$s, 0, 180)
  $p.CloseFigure()
  $g.DrawPath($pen, $p)
  $g.DrawLine($pen, $ox + 5*$s, $oy + 0.5*$s, $ox + 5*$s, $oy + 5.5*$s)
  $g.DrawLine($pen, $ox + 0.3*$s, $oy + 6*$s, $ox + 9.7*$s, $oy + 6*$s)
}

# White-on-transparent glyphs for the action list (20/40 px) and category (28/56 px).
function Save-Glyph([int]$size, [string]$name, [string]$kind) {
  $bmp, $g = New-Canvas $size
  $s = $size / 20.0
  $w = [System.Drawing.Color]::White
  $pen = New-Object System.Drawing.Pen $w, (1.5 * $s)
  $brush = New-Object System.Drawing.SolidBrush $w
  switch ($kind) {
    "mouse" { Draw-Mouse $g $s (5*$s) (2*$s) $pen }
    "color" {
      Draw-Mouse $g ($s * 0.8) (1*$s) (3*$s) $pen
      $g.FillEllipse($brush, 11*$s, 3*$s, 7*$s, 7*$s)
      $g.DrawEllipse($pen, 12*$s, 11*$s, 5*$s, 5*$s)
    }
    "brightness" {
      $g.FillEllipse($brush, 6.5*$s, 6.5*$s, 7*$s, 7*$s)
      for ($i = 0; $i -lt 8; $i++) {
        $a = $i * [Math]::PI / 4
        $g.DrawLine($pen, (10 + [Math]::Cos($a)*5.5)*$s, (10 + [Math]::Sin($a)*5.5)*$s, (10 + [Math]::Cos($a)*8.5)*$s, (10 + [Math]::Sin($a)*8.5)*$s)
      }
    }
    "dpi" {
      $font = New-Object System.Drawing.Font "Segoe UI", (7.5*$s), ([System.Drawing.FontStyle]::Bold), ([System.Drawing.GraphicsUnit]::Pixel)
      $fmt = New-Object System.Drawing.StringFormat; $fmt.Alignment = "Center"; $fmt.LineAlignment = "Center"
      $g.DrawRectangle($pen, 1.5*$s, 4*$s, 17*$s, 12*$s)
      $g.DrawString("DPI", $font, $brush, (New-Object System.Drawing.RectangleF 0, (4*$s), (20*$s), (12.5*$s)), $fmt)
    }
    "live" {
      # Flame outline
      $p = New-Object System.Drawing.Drawing2D.GraphicsPath
      $p.AddBezier(10*$s, 1.5*$s, 13*$s, 6*$s, 17*$s, 9*$s, 16*$s, 13*$s)
      $p.AddBezier(16*$s, 13*$s, 15.5*$s, 17*$s, 12.5*$s, 18.5*$s, 10*$s, 18.5*$s)
      $p.AddBezier(10*$s, 18.5*$s, 7*$s, 18.5*$s, 4*$s, 16.5*$s, 4*$s, 12.5*$s)
      $p.AddBezier(4*$s, 12.5*$s, 4*$s, 9.5*$s, 6.5*$s, 8*$s, 7*$s, 5.5*$s)
      $p.AddBezier(7*$s, 5.5*$s, 8.5*$s, 7*$s, 9*$s, 8.5*$s, 8.5*$s, 10*$s)
      $p.AddBezier(8.5*$s, 10*$s, 10.5*$s, 8*$s, 11*$s, 5*$s, 10*$s, 1.5*$s)
      $p.CloseFigure()
      $g.DrawPath($pen, $p)
    }
    "profile" {
      $font = New-Object System.Drawing.Font "Segoe UI", (11*$s), ([System.Drawing.FontStyle]::Bold), ([System.Drawing.GraphicsUnit]::Pixel)
      $fmt = New-Object System.Drawing.StringFormat; $fmt.Alignment = "Center"; $fmt.LineAlignment = "Center"
      $g.DrawEllipse($pen, 2*$s, 2*$s, 16*$s, 16*$s)
      $g.DrawString("P", $font, $brush, (New-Object System.Drawing.RectangleF 0, (1*$s), (20*$s), (19*$s)), $fmt)
    }
  }
  Save $bmp $g $name
}

# Full-colour squares: plugin icon and each action's starting key picture.
function Save-Key([int]$size, [string]$name, [string]$top, [string]$main, [System.Drawing.Color]$accent) {
  $bmp, $g = New-Canvas $size
  $s = $size / 144.0
  $g.Clear([System.Drawing.Color]::FromArgb(0x1c, 0x1c, 0x1c))
  $g.FillRectangle((New-Object System.Drawing.SolidBrush $accent), 0, 0, $size, 8*$s)
  $fmt = New-Object System.Drawing.StringFormat; $fmt.Alignment = "Center"; $fmt.LineAlignment = "Center"
  $f1 = New-Object System.Drawing.Font "Segoe UI", (22*$s), ([System.Drawing.FontStyle]::Bold), ([System.Drawing.GraphicsUnit]::Pixel)
  $f2 = New-Object System.Drawing.Font "Segoe UI", (40*$s), ([System.Drawing.FontStyle]::Bold), ([System.Drawing.GraphicsUnit]::Pixel)
  $grey = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(0x9a, 0x9a, 0x9a))
  $g.DrawString($top, $f1, $grey, (New-Object System.Drawing.RectangleF 0, (20*$s), $size, (40*$s)), $fmt)
  $g.DrawString($main, $f2, [System.Drawing.Brushes]::White, (New-Object System.Drawing.RectangleF 0, (62*$s), $size, (64*$s)), $fmt)
  Save $bmp $g $name
}

function Save-ColorKey([int]$size, [string]$name) {
  $bmp, $g = New-Canvas $size
  $s = $size / 144.0
  $g.Clear([System.Drawing.Color]::FromArgb(0x1c, 0x1c, 0x1c))
  $g.FillEllipse((New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(64, 0, 255, 0))), 24*$s, 14*$s, 96*$s, 96*$s)
  $g.FillEllipse((New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(0, 255, 0))), 32*$s, 22*$s, 80*$s, 80*$s)
  Save $bmp $g $name
}

foreach ($k in "color", "live", "brightness", "dpi", "profile") {
  Save-Glyph 20 "action-$k.png" $k; Save-Glyph 40 "action-$k@2x.png" $k
}
Save-Glyph 28 "category.png" "mouse"; Save-Glyph 56 "category@2x.png" "mouse"

$green = [System.Drawing.Color]::FromArgb(0x1f, 0x9d, 0x4c)
$blue = [System.Drawing.Color]::FromArgb(0x26, 0xb4, 0xff)
$amber = [System.Drawing.Color]::FromArgb(0xff, 0xbf, 0x00)
$grey = [System.Drawing.Color]::FromArgb(0x3a, 0x3a, 0x3a)
Save-Key 256 "plugin.png" "MOUSE" "RGB" $green; Save-Key 512 "plugin@2x.png" "MOUSE" "RGB" $green
Save-ColorKey 72 "key-color.png"; Save-ColorKey 144 "key-color@2x.png"
$orange = [System.Drawing.Color]::FromArgb(0xff, 0x5a, 0x00)
Save-Key 72 "key-live.png" "LIVE" "FIRE" $orange; Save-Key 144 "key-live@2x.png" "LIVE" "FIRE" $orange
Save-Key 72 "key-brightness.png" "LIGHT" "%" $amber; Save-Key 144 "key-brightness@2x.png" "LIGHT" "%" $amber
Save-Key 72 "key-dpi.png" "DPI" "800" $blue; Save-Key 144 "key-dpi@2x.png" "DPI" "800" $blue
Save-Key 72 "key-profile.png" "PROFILE" "1" $grey; Save-Key 144 "key-profile@2x.png" "PROFILE" "1" $grey
Write-Host "Icons written to $out"
