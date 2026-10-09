from pathlib import Path
import re


def test_hv7_process_action_uses_the_same_final_row_as_hv2():
    html = (Path(__file__).parents[1] / "frontend/index.html").read_text()
    hv2 = re.search(r'<section id="config-hv2".*?(?=\n\s*<!-- Config Section - Hide Video 3)', html, re.S)
    hv7 = re.search(r'<section id="config-hv7".*?(?=\n\s*<!-- Config Section - Hide Image 1)', html, re.S)
    assert hv2 and hv7
    assert 'class="process-buttons-row"' in hv2.group(0)
    assert re.search(
        r'<div class="process-buttons-row">\s*<button id="btn-process-hv7" class="btn-primary">'
        r'\s*Processar com Hide Video 7',
        hv7.group(0),
    )
