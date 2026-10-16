import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from ocr import recognize_receipt
from ocr_layout import ReceiptLines
from ocr_paddle import paddle_result_to_lines, paddle_ocr, _engine


def result():
    return dict(doc_preprocessor_res={'output_img': SimpleNamespace(shape=(1000, 500, 3))},
                rec_texts=['12,50', 'TOTAL', 'Mercadona', '20/09/2026'],
                rec_scores=[.9, .8, .99, .7],
                rec_polys=[[[300, 600], [450, 600], [450, 620], [300, 620]],
                           [[10, 600], [100, 600], [100, 620], [10, 620]],
                           [[10, 10], [400, 10], [400, 70], [10, 70]],
                           [[10, 800], [300, 800], [300, 820], [10, 820]]])


def test_conversion_geometry_confidence_logo_raw_order():
    lines = paddle_result_to_lines(result())
    assert lines == ['Mercadona', 'TOTAL 12,50', '20/09/2026']
    assert lines.raw_ocr == '12,50\nTOTAL\nMercadona\n20/09/2026'
    assert lines.logo_candidates == ['Mercadona']
    assert lines.boxes[0]['confidence'] == .99
    assert lines.boxes[0]['y'] == pytest.approx(.93)
    assert lines.boxes[0]['width'] == pytest.approx(.78)
    assert lines.coordinate_space == 'original'


def test_unwarp_geometry_is_explicitly_processed():
    data = result()
    data['doc_preprocessor_res']['output_img'].shape = (2000, 1000, 3)
    lines = paddle_result_to_lines(data, mode='unwarp')
    assert lines.coordinate_space == 'processed'
    assert lines.image_size == (1000, 2000)
    assert lines.boxes[0]['y'] == pytest.approx(.965)
    del data['doc_preprocessor_res']['output_img']
    with pytest.raises(KeyError):
        paddle_result_to_lines(data, mode='unwarp')


def test_empty():
    data = result()
    for key in ('rec_texts', 'rec_scores', 'rec_polys'):
        data[key] = []
    lines = paddle_result_to_lines(data)
    assert isinstance(lines, ReceiptLines) and not lines
    assert not lines.boxes and not lines.logo_candidates and lines.raw_ocr == ''


@pytest.mark.parametrize('score', [float('nan'), float('inf'), -1, 2])
def test_invalid_confidence(score):
    data = result()
    data['rec_scores'][0] = score
    with pytest.raises(ValueError):
        paddle_result_to_lines(data)


def test_inconsistent_output():
    data = result()
    data['rec_scores'] = []
    with pytest.raises(ValueError):
        paddle_result_to_lines(data)


def test_selector_defaults_and_no_fallback(monkeypatch):
    monkeypatch.delenv('QINNDY_OCR_ENGINE', raising=False)
    with patch('ocr.sys.platform', 'darwin'), patch('ocr_apple.ocr_apple_vision_grouped', return_value=ReceiptLines(['Apple'])):
        assert recognize_receipt('unused') == ['Apple']
    with patch('ocr.sys.platform', 'linux'), pytest.raises(ValueError):
        recognize_receipt('unused')
    monkeypatch.setenv('QINNDY_OCR_ENGINE', 'wrong')
    with pytest.raises(ValueError):
        recognize_receipt('unused')
    monkeypatch.setenv('QINNDY_OCR_ENGINE', 'paddle')
    with patch('ocr_paddle.paddle_ocr', side_effect=RuntimeError('unavailable')), pytest.raises(RuntimeError):
        recognize_receipt('unused')


def test_import_without_native_dependencies():
    code = '''
import sys
class Block:
 def find_spec(self, fullname, *args):
  if fullname.split('.')[0] in {'Vision','Cocoa','Foundation','objc','paddle','paddleocr'}:
   raise ImportError(fullname)
sys.meta_path.insert(0, Block())
import ocr, receipt_service, ocr_paddle, ocr_apple
'''
    subprocess.run([sys.executable, '-c', code], check=True)


@pytest.mark.parametrize('mode', ['plain', 'unwarp'])
def test_adapter_configuration_and_service(mode, monkeypatch):
    monkeypatch.setenv('QINNDY_OCR_ENGINE', 'paddle')
    monkeypatch.setenv('QINNDY_PADDLE_MODE', mode)
    factory = Mock()
    factory.return_value.predict.return_value = [result()]
    _engine.cache_clear()
    try:
        with patch.dict(sys.modules, {'paddleocr': SimpleNamespace(PaddleOCR=factory)}):
            from receipt_service import analyze_receipt
            analysis = analyze_receipt('receipt.jpg')
        assert analysis.receipt.merchant == 'Mercadona'
        assert analysis.receipt.total == 12.5
        factory.assert_called_once_with(lang='es', ocr_version='PP-OCRv5', device='cpu',
            use_doc_orientation_classify=mode == 'unwarp', use_doc_unwarping=mode == 'unwarp',
            use_textline_orientation=mode == 'unwarp')
    finally:
        _engine.cache_clear()


def test_missing_paddle_does_not_break_apple(monkeypatch):
    monkeypatch.setenv('QINNDY_OCR_ENGINE', 'apple')
    with patch.dict(sys.modules, {'paddleocr': None}), patch('ocr_apple.ocr_apple_vision_grouped', return_value=ReceiptLines(['ok'])):
        assert recognize_receipt('unused') == ['ok']
    monkeypatch.setenv('QINNDY_OCR_ENGINE', 'paddle')
    with patch.dict(sys.modules, {'paddleocr': None}), pytest.raises(RuntimeError, match='requirements-ocr-paddle'):
        paddle_ocr('unused')


@pytest.mark.parametrize('polygon', [[], [[0, 0]]*4, [[float('nan'), 0], [1, 2], [3, 4]]])
def test_invalid_geometry(polygon):
    data = result()
    data['rec_polys'][0] = polygon
    with pytest.raises(ValueError):
        paddle_result_to_lines(data)


def test_diagnostic_uses_parser_without_service_or_db(capsys):
    import json
    import ocr_diagnose
    lines = paddle_result_to_lines(result())
    with patch.object(sys, 'argv', ['ocr_diagnose', 'unused.jpg', '--engine', 'paddle']), \
         patch.dict(os.environ), patch('ocr_diagnose.recognize_receipt', return_value=lines), \
         patch('db.add_expense', side_effect=AssertionError('no writes')):
        ocr_diagnose.main()
    output = json.loads(capsys.readouterr().out)
    assert output['receipt']['merchant'] == 'Mercadona'
    assert output['receipt']['total'] == 12.5
    assert output['duration_seconds'] >= 0
