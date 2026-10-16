"""Resize final brand originals; requires Pillow. Run from any directory."""
from pathlib import Path
import json
from PIL import Image
root = Path(__file__).resolve().parents[2]
source = root / 'brand_assets'
icon = Image.open(source / 'qinndy-app-icon-light.png')
assert icon.size[0] == icon.size[1] and icon.mode == 'RGB'
ios = root / 'mobile/ios/Runner/Assets.xcassets/AppIcon.appiconset'
for entry in json.loads((ios / 'Contents.json').read_text())['images']:
    size = round(float(entry['size'].split('x')[0]) * float(entry['scale'][:-1]))
    icon.resize((size, size), Image.Resampling.LANCZOS).save(ios / entry['filename'])
symbol = Image.open(source / 'qinndy-symbol.png').convert('RGBA')
symbol = symbol.crop(symbol.getchannel('A').getbbox())
res = root / 'mobile/android/app/src/main/res'
for density, factor in [('mdpi',1),('hdpi',1.5),('xhdpi',2),('xxhdpi',3),('xxxhdpi',4)]:
    folder = res / ('mipmap-' + density)
    folder.mkdir(exist_ok=True)
    size = round(48 * factor)
    icon.resize((size,size), Image.Resampling.LANCZOS).save(folder / 'ic_launcher.png')
    # 46dp square is wholly inside Android's 66dp safe-zone circle.
    canvas_size = round(108 * factor)
    foreground = Image.new('RGBA', (canvas_size, canvas_size))
    art = symbol.copy()
    art.thumbnail((round(46*factor), round(46*factor)), Image.Resampling.LANCZOS)
    foreground.alpha_composite(art, ((canvas_size-art.width)//2, (canvas_size-art.height)//2))
    foreground.save(folder / 'ic_launcher_foreground.png')
adaptive = res / 'mipmap-anydpi-v26'
adaptive.mkdir(exist_ok=True)
(adaptive / 'ic_launcher.xml').write_text('''<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@color/qinndy_launcher_background"/>
    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>
</adaptive-icon>
''')
(res / 'values/qinndy_launcher.xml').write_text('''<?xml version="1.0" encoding="utf-8"?>
<resources><color name="qinndy_launcher_background">#F7FAF7</color></resources>
''')
favicon = Image.new('RGBA',(64,64))
art = symbol.copy()
art.thumbnail((60,60),Image.Resampling.LANCZOS)
favicon.alpha_composite(art,((64-art.width)//2,(64-art.height)//2))
favicon.save(root / 'web/public/brand/qinndy-favicon.png')
