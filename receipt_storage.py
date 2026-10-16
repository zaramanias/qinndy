from datetime import datetime
from pathlib import Path


def save_upload(folder, content, extension):
    """Сохраняет файл по часам сервера, не перезаписывая существующие файлы."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    extension = extension.lower()
    if extension not in ('.jpg', '.jpeg', '.png', '.webp'):
        raise ValueError('Неподдерживаемый формат изображения.')
    stem = datetime.now().strftime('IMG_%d-%m-%y-%H-%M-%S')
    suffix = 0
    while True:
        path = folder / (stem + (f'_{suffix}' if suffix else '') + extension)
        try:
            out = path.open('xb')
        except FileExistsError:
            suffix += 1
            continue
        try:
            with out:
                out.write(content)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return path
